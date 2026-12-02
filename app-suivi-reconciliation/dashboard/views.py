"""Indicateurs des décisions métier sur les propositions importées."""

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

    request fournit l'utilisateur et le projet GET facultatif ; un projet hors
    portefeuille lève Http404. Compteurs et fraîcheur restent calculés selon les
    règles existantes, par agrégat puis iterator de 500 décisions. Les JSON de
    campagne courante/origine, inutiles à is_current, sont différés uniquement
    ici pour éviter leur duplication. Aucun écrit ni changement des autres vues.
    Retourne la réponse HTML avec projets, compteurs et taux de validation.
    """
    projects = Project.objects.filter(is_active=True).order_by("code")
    if not request.user.is_global_admin:
        projects = projects.filter(portfolio_entries__user=request.user).distinct()
    selected_project = request.GET.get("project", "").strip()
    items = visible(request.user).defer("campaign__metadata", "validation_origin__metadata")
    if selected_project:
        if not projects.filter(code=selected_project).exists():
            raise Http404("Projet inaccessible.")
        items = items.filter(transaction__project__code=selected_project)
    counts = {"draft": 0, "validated": 0, "rejected": 0, "stale": 0}
    states = {"DRAFT": "draft", "VALIDATED": "validated", "REJECTED": "rejected"}
    for row in items.filter(version=0).values("state").annotate(n=Count("pk")):
        counts[states[row["state"]]] += row["n"]
    for line in items.filter(version__gt=0).iterator(chunk_size=500):
        key = "stale" if line.version and not is_current(line) else states[line.state]
        counts[key] += 1
    from reconciliation.global_views import global_controls_for
    from reconciliation.models import Campaign, CampaignInventory
    campaign = Campaign.objects.filter(is_current=True).first()
    odg_controls = global_controls_for(request.user).filter(campaign=campaign,
        odg_rule__isnull=False, current_state="EQUILIBRE")
    odg_sources = CampaignInventory.objects.filter(campaign=campaign, present=True,
        project_code__in=projects.values("code"), data__bap_status="Comptabilisé",
        data__sage_document_number__startswith="ODG")
    if selected_project:
        odg_controls = odg_controls.filter(project_code=selected_project)
        odg_sources = odg_sources.filter(project_code=selected_project)
    odg_rules = {r["odg_rule"]: r["n"] for r in odg_controls.order_by().values("odg_rule").annotate(
        n=Sum(Cast(KeyTextTransform.from_lookup("result__atlas_count"), IntegerField())))}
    odg_total, odg_matched = odg_sources.count(), sum(odg_rules.values())
    return render(
        request,
        "dashboard/index.html",
        {
            "projects": projects,
            "selected_project": selected_project,
            "total": sum(counts.values()),
            "counts": counts,
            "odg_total": odg_total,
            "odg_matched": odg_matched,
            "odg_remaining": odg_total - odg_matched,
            "odg_r1": odg_rules.get("ODG_R1", 0),
            "odg_r2": odg_rules.get("ODG_R2", 0),
            "odg_r3": odg_rules.get("ODG_R3", 0),
            "projects_count": projects.filter(code=selected_project).count()
            if selected_project
            else projects.count(),
            "review_rate": round(counts["validated"] * 100 / sum(counts.values()))
            if sum(counts.values())
            else 0,
            "pending": counts["draft"] + counts["stale"],
        },
    )
