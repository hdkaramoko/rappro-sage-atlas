"""Consultation des photographies et différences, toujours limitée au portefeuille."""

import json
from decimal import Decimal
from time import monotonic

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_GET
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from projects.models import Project

from .campaigns import LABELS
from .models import Campaign, CampaignInventory, CampaignReview, ReviewEvent
from .presentation import history_rows

CHANGES = {
    "NEW": "Nouvelle ligne",
    "UNCHANGED": "Inchangée",
    "CHANGED": "Modifiée",
    "ABSENT": "Absente de l'extraction",
    "RETURNED": "Réapparue",
}
COMPARISONS = {
    "NEW": "Nouvelle revue",
    "UNCHANGED": "Contexte inchangé",
    "CHANGED": "À revoir",
    "CARRIED": "Validation reprise",
}


def projects_for(user):
    """Retourne les projets consultables par cet utilisateur."""
    items = Project.objects.all()
    return items if user.is_global_admin else items.filter(portfolio_entries__user=user)


def inventory_for(user):
    """Filtre les inventaires historiques selon les projets autorisés."""
    rows = CampaignInventory.objects.filter(campaign__published=True)
    return (
        rows
        if user.is_global_admin
        else rows.filter(project_code__in=projects_for(user).values("code"))
    )


def reviews_for(user):
    """Charge les photographies autorisées sans dépendre des sources courantes."""
    return CampaignReview.objects.filter(
        campaign__published=True, project__in=projects_for(user)
    ).select_related("campaign", "group", "project")


def campaigns_for(user):
    """Rend consultables les campagnes contenant des projets du portefeuille."""
    if user.is_global_admin:
        return Campaign.objects.all()
    ids = inventory_for(user).values("campaign_id")
    reviewed = reviews_for(user).values("campaign_id")
    from .models import CampaignReduction
    reduced = CampaignReduction.objects.filter(projects__in=projects_for(user)).values("campaign_id")
    return Campaign.objects.filter(Q(pk__in=ids) | Q(pk__in=reviewed) | Q(pk__in=reduced))


def snapshot_campaign_for(user, pk):
    """Privilégie l'habilitation de la photographie ; conserve le repli exact hérité."""
    if user.is_global_admin or reviews_for(user).filter(campaign_id=pk).exists():
        return get_object_or_404(Campaign.objects.all(), pk=pk)
    from .historical_observations import certification
    from .models import HistorySource

    candidate = Campaign.objects.filter(pk=pk).first()
    if candidate and HistorySource.objects.filter(
        campaign=candidate, project_code__in=projects_for(user).values("code")
    ).exists():
        try:
            if certification(candidate, deadline=monotonic() + 2)["certified"]:
                return candidate
        except TimeoutError:
            pass
    return get_object_or_404(campaigns_for(user), pk=pk)


@login_required
@require_GET
def campaign_list(request):
    """Présente les campagnes accessibles avec pagination."""
    page = Paginator(campaigns_for(request.user), 25).get_page(request.GET.get("page"))
    return render(
        request,
        "reconciliation/campaigns.html",
        {"page": page, "page_range": page.paginator.get_elided_page_range(page.number)},
    )


@login_required
@require_GET
def campaign_detail(request, pk):
    """Expose les différences d’inventaire et décisions de cette photographie."""
    campaign = snapshot_campaign_for(request.user, pk)
    reduced = campaign.inventory_state != "FULL"
    if reduced and request.GET.get("tab") == "inventory":
        from .reduced_views import unavailable
        return unavailable(campaign)
    from .historical_observations import certification

    try:
        certified = (
            certification(campaign, deadline=monotonic() + 2)
            if not campaign.is_current and not reduced else {"certified": False}
        )
    except TimeoutError:
        certified = {"certified": False, "reason": "certification_bornee_non_achevee"}
    projected = certified["certified"]
    if projected:
        from .models import HistorySource
        inventory = HistorySource.objects.filter(campaign=campaign)
        if not request.user.is_global_admin:
            inventory = inventory.filter(project_code__in=projects_for(request.user).values("code"))
    else:
        inventory = (inventory_for(request.user).filter(campaign=campaign)
                     if not reduced else CampaignInventory.objects.none())
    reviews = reviews_for(request.user).filter(campaign=campaign)
    project = request.GET.get("project", "").strip()
    if project:
        inventory = inventory.filter(project_code=project)
        reviews = reviews.filter(project__code=project)
    change_field = "payload__inventory__change" if projected else "change"
    counts = [
        {"label": CHANGES.get(row[change_field], row[change_field]), "value": row["n"]}
        for row in inventory.values(change_field).annotate(n=Count("pk"))
    ]
    tab = request.GET.get("tab", "reviews")
    query = request.GET.get("q", "").strip()
    change = request.GET.get("change", "")
    rows = inventory if tab == "inventory" else reviews
    if tab == "inventory":
        if change in CHANGES:
            rows = rows.filter(**{change_field: change})
        if query:
            rows = rows.filter(Q(source_id__icontains=query) | Q(project_code__icontains=query))
    else:
        tab = "reviews"
        if change in COMPARISONS:
            rows = rows.filter(comparison=change)
        if query:
            rows = rows.filter(
                Q(source__source_id__icontains=query) | Q(project__code__icontains=query)
            )
    order = "inventory_id" if projected and tab == "inventory" else "pk"
    page = Paginator(rows.order_by(order), 50).get_page(request.GET.get("page"))
    if projected and tab == "inventory":
        from .history_content import logical_payload, resolved_batches
        from .history_sources import restore
        page.object_list = [restore(CampaignInventory, logical_payload(record, proofs)["inventory"])
                            for records, proofs in resolved_batches(page.object_list)
                            for record in records]
    for row in page:
        if tab == "inventory":
            row.change_label = CHANGES[row.change]
            row.details = [
                {"label": LABELS.get(key, key), **value} for key, value in row.differences.items()
            ]
            status = row.differences.get("bap_status", {})
            row.exited_matching = (
                status.get("before") == "Envoyé SAGE" and status.get("after") != "Envoyé SAGE"
            )
        else:
            row.comparison_label = COMPARISONS.get(row.comparison, row.comparison)
            row.validation_date = parse_datetime(row.decision.get("validated_at") or "")
    return render(
        request,
        "reconciliation/campaign.html",
        {
            "campaign": campaign,
            "inventory_reduced": reduced,
            "historical_observations": projected,
            "historical_source_uncertified": not campaign.is_current and not projected and not reduced,
            "counts": counts,
            "page": page,
            "tab": tab,
            "project": project,
            "query": query,
            "change": change,
            "changes": CHANGES.items() if tab == "inventory" else COMPARISONS.items(),
            "projects": projects_for(request.user).order_by("code"),
            "page_range": page.paginator.get_elided_page_range(page.number),
        },
    )


@login_required
@require_GET
def campaign_review(request, pk):
    """Affiche une revue autorisée, ses preuves et son contexte BAP de campagne.

    Lecture seule ; l'historique ne vient jamais d'une campagne ultérieure.
    Retourne HTML ou 404 hors portefeuille, sans modifier la décision conservée.
    """
    row = get_object_or_404(reviews_for(request.user), pk=pk)
    from .bap_history import snapshot_history
    bap_history = snapshot_history(row)
    source_labels = {
        "source_id": "Id Atlas",
        "project_code": "Projet",
        "fiscal_year": "Année",
        "source_project_label": "Libellé projet",
        "atlas_label": "Libellé Atlas",
        "activity": "Activité",
        "budget_line_code": "Code ligne budgétaire",
        "budget_line_label": "Libellé ligne budgétaire",
        "atlas_expense_nature": "Nature de dépense Atlas",
        "sage_third_party_code": "Code tiers SAGE",
        "third_party_name": "Nom du tiers",
        "sage_bap_number": "BAP SAGE",
        "bap_status": "Statut BAP",
        "payment_location": "Lieu de paiement",
        "payment_method": "Moyen de paiement",
        "total_project_charges": "Charges projet (€)",
        "total_sage_charges": "Charges SAGE (€)",
        "rebillable_amount": "Montant refacturables",
        "planned_unit_price": "Prix unitaire prévu",
        "unit_count": "Nombre d'unités",
        "sage_document_number": "Pièce dans Atlas",
        "accounting_date": "Date comptable",
    }
    events = ReviewEvent.objects.filter(line_id=row.line_id, campaign=row.campaign).select_related(
        "actor"
    )
    return render(
        request,
        "reconciliation/campaign_review.html",
        {
            "snapshot": row,
            "bap_history": bap_history,
            "piece_check": row.group.data.get("piece_coherence"),
            "piece_active": row.campaign.metadata.get("piece_coherence_mode") == "ACTIVE",
            "piece_assignment": row.decision.get("automatic_assignment"),
            "source_fields": [(label, row.source.get(key)) for key, label in source_labels.items()],
            "comparison_label": COMPARISONS.get(row.comparison, row.comparison),
            "validated_at": parse_datetime(row.decision.get("validated_at") or ""),
            "events": list(history_rows(events[:50])),
            "siblings": reviews_for(request.user).filter(group=row.group),
        },
    )


@login_required
@require_GET
def campaign_export(request, pk):
    """Exporte en XLSX les décisions validées et actuelles de la campagne pk autorisée.

    Lit uniquement les photographies et conserve la provenance. Les liens Lot 2
    fournissent leurs allocations réelles dans la colonne manuelle existante,
    sans devenir des preuves moteur. Montants EUR en Decimal, lecture par lots,
    aucun recalcul ni modification des sources/décisions. Retourne HttpResponse.
    """
    campaign = snapshot_campaign_for(request.user, pk)
    rows = reviews_for(request.user).filter(
        campaign=campaign, decision__state="VALIDATED", decision__current=True
    )
    project = request.GET.get("project", "").strip()
    if project:
        rows = rows.filter(project__code=project)
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = (
        f'attachment; filename="conservation-campagne-{campaign.pk}.xlsx"'
    )
    book = Workbook(write_only=True)
    headers = [
        "Id",
        "Code projet",
        "Année",
        "Statut BAP",
        "Total charges SAGE (€)",
        "N° pièce SAGE",
        "Date comptable",
        "Commentaire",
        "Version",
        "Signature source",
        "Campagne",
        "Date de validation",
        "Validé par",
        "Campagne de validation d'origine",
        "Validation reprise",
        "Affectation métier",
        "Écritures SAGE affectées",
        "Diagnostic multiples",
        "Origine de décision",
        "Règle automatique",
        "Affectation automatique SAGE",
    ]
    sheet = book.create_sheet("Corrections validées")
    sheet.append(headers)
    count, part = 0, 1
    try:
        for row in rows.iterator(chunk_size=500):
            if count == 1_048_575:
                part += 1
                sheet = book.create_sheet(f"Corrections {part}")
                sheet.append(headers)
                count = 0
            decision, source = row.decision, row.source
            resolved = decision["effective"]
            values = [
                source["source_id"],
                source["project_code"],
                source["fiscal_year"],
                resolved["status"],
                Decimal(str(resolved["amount"])),
                resolved["document"],
                resolved["date"],
                decision["comment"],
                decision["version"],
                decision["source_signature"],
                campaign.name,
                decision.get("validated_at"),
                decision.get("actor"),
                decision.get("origin_name"),
                decision.get("origin_id") != campaign.pk,
                "INVENTORY_MANUAL" if decision.get("inventory_link") else "MANUAL_MATCH" if decision.get("manual_assignment") else "",
                json.dumps((decision.get("inventory_link") or {}).get("allocations", decision.get("manual_assignment", [])), ensure_ascii=False),
                json.dumps(decision.get("multiple_diagnostic", {}), ensure_ascii=False),
                decision.get("validation_source", "MANUAL"),
                decision.get("auto_validation_rule", ""),
                json.dumps(decision.get("automatic_assignment", {}), ensure_ascii=False),
            ]
            cells = []
            for value in values:
                cell = WriteOnlyCell(sheet, value)
                if isinstance(value, str):
                    cell.data_type = "s"
                cells.append(cell)
            sheet.append(cells)
            count += 1
        book.save(response)
    finally:
        book.close()
    return response
