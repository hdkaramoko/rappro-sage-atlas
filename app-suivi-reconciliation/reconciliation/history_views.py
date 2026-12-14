"""Lecture autonome, avec habilitations courantes et aucune confiance dans l'auteur figé."""

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET

from .campaign_views import projects_for
from .history import event_body, read_context
from .models import Campaign, CampaignAction, CampaignReview, ReviewEvent, SalaryEvent

LABELS = {
    "project_code": "Projet",
    "fiscal_year": "Exercice",
    "source_id": "Id Atlas",
    "display_bap": "BAP Atlas",
    "sage_bap_number": "BAP SAGE",
    "bap_status": "Statut BAP",
    "sage_document_number": "Pièce SAGE",
    "accounting_date": "Date comptable",
    "sage_third_party_code": "Tiers SAGE",
    "atlas_label": "Libellé Atlas",
    "sage_label": "Libellé SAGE",
    "total_sage_charges": "Charges SAGE source",
    "total_project_charges": "Charges projet source",
    "currency": "Devise",
    "amount": "Montant",
}


@login_required
@require_GET
def event_detail(request, kind, pk):
    model = {"action": CampaignAction, "review": ReviewEvent, "salary": SalaryEvent}.get(kind)
    if model is None:
        raise Http404
    event = get_object_or_404(model, pk=pk)
    context = read_context(event)
    body = event_body(event)
    source = context.get("source", {})
    campaign_id = (context.get("campaign") or {}).get("id")
    if not source.get("project_code") or not campaign_id:
        # Compatibilité héritée : uniquement la source exacte, jamais la ligne courante.
        if kind == "action":
            source = event.inventory.data
            campaign_id = event.inventory.campaign_id
        elif kind == "review":
            source = copy_source = dict(event.snapshot.get("source", {}).get("atlas", {}))
            copy_source["project_code"] = (
                CampaignReview.objects.filter(campaign_id=event.campaign_id, line_id=event.line_id)
                .values_list("source__project_code", flat=True)
                .first()
            )
            campaign_id = event.campaign_id
        else:
            source = {"project_code": event.line.project_code}
            campaign_id = event.campaign_id
    projects = {source.get("project_code")}
    origin = body.get("after", {}).get("source", {}).get("project_code")
    if origin:
        projects.add(origin)
    allowed = set(
        projects_for(request.user).filter(code__in=projects).values_list("code", flat=True)
    )
    if (
        None in projects
        or projects != allowed
        or not Campaign.objects.filter(pk=campaign_id).exists()
    ):
        raise Http404
    before, after = (
        body.get("before", body.get("data", {}).get("before")),
        body.get("after", body.get("values", body.get("data", {}).get("after"))),
    )
    proof = context.get("evidence_payload") or {}
    sage = (
        [row["data"]["entry"] for row in proof.get("sage", [])]
        if isinstance(proof.get("sage"), list)
        else []
    )
    if proof.get("entry"):
        sage.append(proof["entry"])
    sage.extend(body.get("manual_assignment", []))
    if (body.get("automatic_assignment") or {}).get("entry"):
        sage.append(body["automatic_assignment"]["entry"])
    from .presentation import history_rows

    changes = list(history_rows([event]))[0].changes if kind == "review" else []
    from .partial_allocation import piece_available

    capacities = (
        [
            (key, piece_available(value))
            for key, value in body.get("after", {}).get("controls", {}).items()
        ]
        if kind == "action"
        else []
    )
    return render(
        request,
        "reconciliation/history_event.html",
        {
            "event": event,
            "frozen": context,
            "source_fields": [(LABELS[k], v) for k, v in source.items() if k in LABELS],
            "before": before,
            "after": after,
            "body": body,
            "changes": changes,
            "sage": sage,
            "capacities": capacities,
            "comment": body.get("comment")
            or (body.get("after") or {}).get("request", {}).get("comment", "")
            if kind != "salary"
            else "",
        },
    )
