"""Indicateurs des décisions métier sur les propositions importées."""

from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.db.models import Count, IntegerField, Sum
from django.db.models.functions import Cast
from django.db.models.fields.json import KeyTextTransform
from django.http import Http404
from django.shortcuts import render

from projects.models import Project
from reconciliation.review import is_current
from reconciliation.review_views import visible


@login_required
def index(request):
    """Affiche les indicateurs du périmètre autorisé et de la campagne courante.

    Le département GET intersecte le portefeuille actif ; les associations
    historisées de la campagne alimentent les choix. Compteurs et fraîcheur suivent les
    règles existantes, par agrégat puis iterator de 500 décisions. Les JSON de
    campagne courante/origine, inutiles à is_current, sont différés uniquement
    ici pour éviter leur duplication. Aucun écrit ni changement des autres vues.
    Retourne la réponse HTML avec projets, compteurs et taux de validation.
    """
    projects = Project.objects.filter(is_active=True).order_by("code")
    if not request.user.is_global_admin:
        projects = projects.filter(portfolio_entries__user=request.user).distinct()
    from reconciliation.departments import department_filter
    from reconciliation.models import Campaign, CampaignInventory
    campaign = Campaign.objects.filter(is_current=True).annotate(
        dashboard_department_policy=KeyTextTransform("department_policy", "metadata")).only("pk").first()
    if campaign:
        # The shared filter needs only this policy, never the large metadata blob.
        campaign.metadata = {"department_policy": campaign.dashboard_department_policy}
    projects, department_menu = department_filter(projects, campaign, request, "code")
    requested = request.GET.getlist("department")
    allowed = {choice["value"] for choice in department_menu["choices"]}
    if "" not in requested and any(value not in allowed for value in requested):
        raise Http404("Département inaccessible.")
    selected_departments = department_menu["selected"]
    items = visible(request.user).defer("campaign__metadata", "validation_origin__metadata")
    items = items.filter(transaction__project__in=projects)
    counts = {"draft": 0, "validated": 0, "rejected": 0, "stale": 0}
    states = {"DRAFT": "draft", "VALIDATED": "validated", "REJECTED": "rejected"}
    for row in items.filter(version=0).values("state").annotate(n=Count("pk")):
        counts[states[row["state"]]] += row["n"]
    for line in items.filter(version__gt=0).iterator(chunk_size=500):
        key = "stale" if line.version and not is_current(line) else states[line.state]
        counts[key] += 1
    from reconciliation.global_views import global_controls_for
    odg_controls = global_controls_for(request.user).filter(campaign=campaign,
        project_code__in=projects.values("code"), odg_rule__isnull=False, current_state="EQUILIBRE")
    odg_sources = CampaignInventory.objects.filter(campaign=campaign, present=True,
        project_code__in=projects.values("code"), data__bap_status="Comptabilisé",
        data__sage_document_number__startswith="ODG")
    odg_rules = {r["odg_rule"]: r["n"] for r in odg_controls.order_by().values("odg_rule").annotate(
        n=Sum(Cast(KeyTextTransform.from_lookup("result__atlas_count"), IntegerField())))}
    odg_total, odg_matched = odg_sources.count(), sum(odg_rules.values())
    from reconciliation.campaign_views import inventory_for
    from reconciliation.reexamination import pending_inventory
    reexamine_count = pending_inventory(inventory_for(request.user).filter(
        campaign=campaign, present=True, project_code__in=projects.values("code"))).count()
    return render(
        request,
        "dashboard/index.html",
        {
            "department_choices": department_menu["choices"],
            "selected_departments": selected_departments,
            "department_query": urlencode({"department": selected_departments}, doseq=True),
            "total": sum(counts.values()),
            "counts": counts,
            "reexamine_count": reexamine_count,
            "odg_total": odg_total,
            "odg_matched": odg_matched,
            "odg_remaining": odg_total - odg_matched,
            "odg_r1": odg_rules.get("ODG_R1", 0),
            "odg_r2": odg_rules.get("ODG_R2", 0),
            "odg_r3": odg_rules.get("ODG_R3", 0),
            "projects_count": projects.count(),
            "review_rate": round(counts["validated"] * 100 / sum(counts.values()))
            if sum(counts.values())
            else 0,
            "pending": counts["draft"] + counts["stale"],
        },
    )
