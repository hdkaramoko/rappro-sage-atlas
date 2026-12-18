"""API du parcours d'export asynchrone, réservée aux superadministrateurs."""

from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from . import export_jobs
from .corrected_jdd import ReconstructionBlocked, reconstruct_jdd
from .export_models import ExportRequest
from .export_views import SelectionForm, block_message
from .jdd_export import ExportUnavailable, authorize, check_capacity, counts, final_authorization
from .models import Campaign

SALT = "corrected-jdd-async-selection-v1"


def protected(view):
    @transaction.non_atomic_requests
    @login_required
    @never_cache
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_active or not request.user.is_superuser:
            raise PermissionDenied
        try:
            return view(request, *args, **kwargs)
        except ExportUnavailable as exc:
            return JsonResponse({"error": str(exc)}, status=409)
        except ReconstructionBlocked as exc:
            return JsonResponse({"error": block_message(exc)}, status=409)

    return wrapped


def describe(job):
    now = timezone.now()
    elapsed_start = job.started_at or job.created_at
    elapsed = max(0, ((job.finished_at or now) - elapsed_start).total_seconds())
    return {
        "id": str(job.pk),
        "state": job.state,
        "label": job.get_state_display(),
        "created_at": job.created_at.isoformat(),
        "expires_at": job.expires_at.isoformat() if job.expires_at else None,
        "error": job.error,
        "size": job.size,
        "filename": job.filename,
        "projects": job.projects,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "cancel_requested_at": (
            job.cancel_requested_at.isoformat() if job.cancel_requested_at else None
        ),
        "elapsed_seconds": elapsed,
        "total_rows": job.total_rows,
        "processed_rows": job.processed_rows,
        "progress_percent": (
            round(100 * job.processed_rows / job.total_rows, 1) if job.total_rows else None
        ),
        "phase": job.phase,
        "waiting_warning_seconds": settings.EXPORT_STALE_SECONDS,
        "cancel_url": (
            reverse("reconciliation:export-cancel", args=[job.pk])
            if job.state in {ExportRequest.State.WAITING, ExportRequest.State.RUNNING}
            else None
        ),
        "generated_at": (
            (job.finished_at or job.heartbeat_at).isoformat()
            if job.state == ExportRequest.State.READY and job.heartbeat_at
            else None
        ),
        "status_url": reverse("reconciliation:export-status", args=[job.pk]),
        "download_url": (
            reverse("reconciliation:export-download", args=[job.pk])
            if job.state == ExportRequest.State.READY and job.expires_at > timezone.now()
            else None
        ),
    }


@protected
@require_GET
def preview(request):
    campaign = Campaign.objects.filter(
        is_current=True,
        inventory_complete=True,
        inventory_state="FULL",
    ).first()
    if campaign is None:
        raise ExportUnavailable("Aucune campagne exportable.")
    form = SelectionForm(request.GET, user=request.user, campaign=campaign)
    if not form.is_valid():
        return JsonResponse(
            {"error": "Sélection invalide", "fields": form.errors.get_json_data()}, status=400
        )
    codes = form.selected_codes()
    authorize(request.user.pk, codes)
    final_authorization(request.user.pk, campaign.pk, codes)
    totals = counts(campaign, codes)
    check_capacity(totals["total"], limit=settings.EXPORT_MAX_ROWS)
    service = reconstruct_jdd(campaign, codes)
    return JsonResponse(
        {
            "counts": totals,
            "projects": codes,
            "campaign": campaign.pk,
            "partial": service.summary.status == "partial",
            "selection": signing.dumps(
                {"user": request.user.pk, "campaign": campaign.pk, "projects": codes},
                salt=SALT,
                compress=True,
            ),
        }
    )


@protected
@require_POST
def create(request):
    try:
        data = signing.loads(request.POST.get("selection", ""), salt=SALT, max_age=900)
    except signing.BadSignature as exc:
        raise ExportUnavailable("Sélection expirée ou modifiée. Refaire l'aperçu.") from exc
    if not isinstance(data, dict) or data.get("user") != request.user.pk:
        raise PermissionDenied
    job = export_jobs.create(request.user.pk, data["campaign"], data["projects"])
    return JsonResponse(describe(job), status=202)


@protected
@require_GET
def current(request):
    # Un point de reprise après reconnexion, pas un écran d'historique.
    job = ExportRequest.objects.filter(owner=request.user).order_by("-created_at").first()
    if job is None:
        return JsonResponse({"export": None})
    export_jobs.owner_access(request.user.pk, job)
    return JsonResponse({"export": describe(job)})


@protected
@require_GET
def status(request, pk):
    job = get_object_or_404(ExportRequest, pk=pk, owner=request.user)
    export_jobs.owner_access(request.user.pk, job)
    return JsonResponse(describe(job))


@protected
@require_POST
def cancel(request, pk):
    job = get_object_or_404(ExportRequest, pk=pk, owner=request.user)
    job = export_jobs.request_cancel(request.user.pk, job)
    return JsonResponse(describe(job), status=202 if job.state == "RUNNING" else 200)


@protected
@require_GET
def download(request, pk):
    job = get_object_or_404(ExportRequest, pk=pk, owner=request.user)
    stream = export_jobs.DownloadStream(job, request.user.pk)
    try:
        response = FileResponse(
            stream,
            as_attachment=True,
            filename=job.filename,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        response["Content-Length"] = str(job.size)
        response["Cache-Control"] = "private, no-store"
        return response
    except BaseException:
        stream.close()
        raise
