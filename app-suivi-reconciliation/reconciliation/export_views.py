"""Sélection explicite du portefeuille et téléchargement POST du JDD corrigé."""

import logging

from django import forms
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.http import FileResponse
from django.shortcuts import render
from django.utils.formats import number_format
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from reconciliation_contract.corrected_jdd import IncompleteJdd

from .campaign_views import projects_for
from .corrected_jdd import ReconstructionBlocked, reconstruct_jdd
from .jdd_export import (
    ExportUnavailable,
    capacity,
    check_capacity,
    counts,
    final_authorization,
    generate,
    reference_date,
)
from .matrix import CHOICES, UNAVAILABLE, apply_filter, available
from .models import Campaign, CampaignDepartment

logger = logging.getLogger(__name__)
SALT = "corrected-jdd-selection-v1"


class SelectionForm(forms.Form):
    mode = forms.ChoiceField(
        label="Périmètre",
        choices=(
            ("selection", "Choisir des départements ou projets"),
            ("portfolio", "Tout mon portefeuille"),
        ),
    )
    departments = forms.MultipleChoiceField(label="Départements", required=False)
    projects = forms.MultipleChoiceField(label="Projets", required=False)
    matrix = forms.ChoiceField(label="Matrice", required=False, choices=CHOICES)

    def __init__(self, *args, user, campaign, **kwargs):
        super().__init__(*args, **kwargs)
        if not available(campaign):
            self.fields["matrix"].disabled = True
            self.fields["matrix"].help_text = UNAVAILABLE
        value = self.data.get("matrix", "") if available(campaign) else ""
        self.portfolio = list(projects_for(user).order_by("code").values_list("code", "label"))
        self.matrix_codes = (
            set(
                apply_filter(projects_for(user), campaign, value, "code")
                .values_list("code", flat=True)
            )
            if value in ("yes", "no") else {code for code, _ in self.portfolio}
        )
        self.department_rows = list(
            CampaignDepartment.objects.filter(
                campaign=campaign, project_code__in=[code for code, _ in self.portfolio]
            ).values_list("project_code", "consolidated")
        )
        self.fields["projects"].choices = [
            (code, f"{code} — {label}") for code, label in self.portfolio
        ]
        self.fields["departments"].choices = [
            (value, value or "Non renseigné")
            for value in sorted({d for _, d in self.department_rows})
        ]

    def selected_codes(self):
        chosen = set(self.cleaned_data["projects"])
        departments = set(self.cleaned_data["departments"])
        if self.cleaned_data["mode"] == "portfolio":
            if chosen or departments:
                raise ExportUnavailable(
                    "Choisissez un périmètre unique : portefeuille ou sélection."
                )
            return tuple(code for code, _ in self.portfolio if code in self.matrix_codes)
        by_department = {
            code for code, department in self.department_rows if department in departments
        }
        return tuple(
            sorted(
                (chosen & by_department) & self.matrix_codes
                if departments and chosen
                else by_department & self.matrix_codes
                if departments
                else chosen & self.matrix_codes
            )
        )


def block_message(error):
    if error.code == "individual_distribution":
        if (
            error.source_id is not None
            and error.retained is not None
            and error.assigned is not None
        ):

            def euros(value):
                digits = len(format(value, "f").partition(".")[2].rstrip("0"))
                return number_format(value, decimal_pos=max(2, digits), force_grouping=True)

            retained = euros(error.retained)
            assigned = euros(error.assigned)
            return (
                f"Export bloqué pour le projet {error.project}, ligne Atlas {error.source_id}. "
                f"Montant retenu : {retained} € ; somme des parts affectées : {assigned} €."
            )
        return (
            "Export bloqué : la ventilation individuelle ne peut pas être établie. "
            "Consultez les rapprochements du périmètre."
        )
    return (
        "Export bloqué : les données de cette campagne ne permettent pas de produire "
        "un fichier cohérent. Consultez les rapprochements ou relancez après vérification."
    )


@transaction.non_atomic_requests
@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def exports(request):
    if not request.user.is_active or not request.user.is_superuser:
        raise PermissionDenied
    campaign = Campaign.objects.filter(
        is_current=True, inventory_complete=True, inventory_state="FULL"
    ).first()
    context = {
        "campaign": campaign,
        "limit": capacity(),
        "reference": reference_date(campaign) if campaign else None,
    }
    status = 200
    try:
        if request.method == "POST":
            try:
                selection = signing.loads(request.POST.get("selection", ""), salt=SALT, max_age=900)
            except signing.BadSignature as exc:
                raise ExportUnavailable(
                    "La sélection a expiré ou a été modifiée. Rechargez la page."
                ) from exc
            if selection["user"] != request.user.pk:
                raise PermissionDenied
            codes = tuple(selection["projects"])
            supplied = tuple(sorted(set(request.POST.getlist("projects"))))
            if supplied != codes or str(selection["campaign"]) != request.POST.get("campaign"):
                raise PermissionDenied
            if not campaign or selection["campaign"] != campaign.pk:
                raise ExportUnavailable(
                    "La campagne a changé. Rechargez la page et relancez l'export."
                )
            output, filename = generate(request.user.pk, campaign.pk, codes)
            try:
                response = FileResponse(
                    output,
                    as_attachment=True,
                    filename=filename,
                    content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
                response["Cache-Control"] = "private, no-store"
                return response
            except BaseException:
                output.close()
                raise
        if campaign:
            form = SelectionForm(request.GET or None, user=request.user, campaign=campaign)
            context.update(form=form, reference=reference_date(campaign), portfolio=form.portfolio)
            selected_departments = set(request.GET.getlist("departments"))
            by_department = {
                code
                for code, department in form.department_rows
                if department in selected_departments
            }
            context["project_options"] = [
                (code, label)
                for code, label in form.portfolio
                if (not selected_departments or code in by_department) and code in form.matrix_codes
            ]
            context["selected_projects"] = request.GET.getlist("projects")
            if request.GET:
                if not set(request.GET.getlist("projects")).issubset(
                    {code for code, _ in form.portfolio}
                ):
                    raise PermissionDenied
                if not form.is_valid():
                    raise ExportUnavailable(
                        "La sélection est invalide ou n'appartient plus à votre portefeuille."
                    )
                codes = form.selected_codes()
                context["selected_codes"] = codes
                service = reconstruct_jdd(campaign, codes)
                context["partial"] = service.summary.status == "partial"
                context["missing_count"] = len(service.summary.unavailable_columns)
                context["missing_exact"] = "jdd_source" in campaign.metadata
                context["counts"] = counts(campaign, codes)
                check_capacity(context["counts"]["total"])
                context["selection"] = signing.dumps(
                    {"user": request.user.pk, "campaign": campaign.pk, "projects": codes},
                    salt=SALT,
                    compress=True,
                )
    except PermissionDenied:
        context["error"] = "Accès refusé : votre compte ou le périmètre demandé n'est pas autorisé."
        status = 403
    except ReconstructionBlocked as exc:
        try:
            if request.method == "POST":
                final_authorization(request.user.pk, campaign.pk, codes)
            context["error"] = block_message(exc)
            status = 409
        except (PermissionDenied, ExportUnavailable, DatabaseError):
            context["error"] = "La campagne ou vos droits ont changé. Rechargez la sélection."
            status = 403
    except ExportUnavailable as exc:
        context["error"] = str(exc)
        status = 409
    except IncompleteJdd:
        context["error"] = (
            "Le fichier ne peut pas être produit avec les types ou la précision "
            "disponibles. Réduisez le périmètre ou vérifiez les données."
        )
        status = 409
    except (DatabaseError, BlockingIOError):
        context["error"] = "Export indisponible pendant cette opération. Réessayez ultérieurement."
        status = 503
    except Exception:
        logger.exception("Échec de génération du JDD corrigé")
        context["error"] = "La génération a échoué. Aucun fichier n'a été publié."
        status = 500
    if campaign and "form" not in context:
        form = SelectionForm(user=request.user, campaign=campaign)
        context.update(form=form, portfolio=form.portfolio, project_options=form.portfolio)
    return render(request, "reconciliation/exports.html", context, status=status)
