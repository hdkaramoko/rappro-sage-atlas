"""Façade métier des contrôles globaux matérialisés, sans second moteur."""

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Case, CharField, F, Q, Value, When
from django.db.models.functions import Coalesce, NullIf, Substr, Upper
from django.db.models.fields.json import KeyTextTransform
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET

from .campaign_views import inventory_for, projects_for
from .journey import filter_menu, safe_return, selections
from .models import Campaign, CampaignGlobalControl, ControlContribution, ManualAllocation, ReviewControlContext


def global_controls_for(user):
    """Retourne les contrôles publiés du portefeuille avec leur résultat courant.

    Le statut stocké n'est pas remplacé par une égalité calculée dans la vue.
    Les colonnes techniques current_state/has_pending sont actualisées lors des
    écritures métier. Les filtres d'état n'explorent aucun JSON ni sous-requête
    corrélée. Une recherche textuelle explicite peut encore filtrer l'identité JSON.
    Le JSON courant n'est chargé que pour la page demandée ou la fiche précise.
    """
    return CampaignGlobalControl.objects.filter(campaign__published=True,
        project_code__in=projects_for(user).values("code")).select_related("campaign").annotate(
            result=Coalesce("current_data", "data"), pending=F("has_pending"),
            financial_state=Case(
                When(accounting__data__generated_salary__0__isnull=False,
                    then=Case(When(current_state__in=['INDETERMINE', 'EXCLU'], then=F('current_state')),
                              When(accounting__state='CADRE', then=Value('EQUILIBRE')),
                              default=Value('ECART'), output_field=CharField())),
                default=F('current_state'), output_field=CharField()))


def financial_result(control):
    """Ajoute les contributions générées sans altérer la preuve source du matching."""
    from decimal import Decimal
    from reconciliation_contract import money
    accounting = getattr(control, 'accounting', None)
    generated = accounting.data.get('generated_salary', []) if accounting else []
    if generated:
        result = dict(control.result)
        total = sum((money(row['amount']) for row in generated), Decimal(0))
        result['generated_total'] = str(total)
        if money(result.get('accounted_total')) is not None:
            result['accounted_total'] = str(money(result['accounted_total']) + total)
        if money(result.get('gap')) is not None:
            gap = money(result['gap']) + total
            result['gap'] = str(gap)
            if result['state'] not in ('INDETERMINE', 'EXCLU'):
                result['state'] = 'EQUILIBRE' if abs(gap) <= money(control.campaign.metadata.get('tolerance', '.01')) else 'ECART'
        control.result = result
    return control


def with_piece_type(rows):
    """Annote le type des contrôles autorisés, sans recalcul ni écriture.

    Réutilise la projection de cadrage si disponible ; le JSON est le repli des
    anciens contrôles. Une cascade ODG est explicitement typée ODG. Les groupes
    historiques sans type fiable restent ODS/ODG ; les mixtes restent distincts.
    """
    fallback = Case(When(result__odg__policy="odg-accounted-cascade-v1", then=Value("ODG")),
        When(result__identity__strategy="ODS_ODG_BY_GROUP", then=Value("ODS/ODG")),
        default=Coalesce(NullIf(Upper(Substr(KeyTextTransform.from_lookup("result__identity__parts__2"), 1, 3)), Value("")), Value("NA")),
        output_field=CharField())
    return rows.annotate(filter_piece_type=Coalesce(NullIf(F("accounting__piece_type"), Value("")), fallback))


def control_workspace(request):
    """Affiche les anomalies courantes par défaut, avec filtres et pagination serveur.

    Appelé depuis la vue authentifiée Mes rapprochements. Les choix GET multiples
    filtrent current_state ; Toutes retire cette restriction. Les anciennes URL
    ANOMALY/RECONCILED/EXCLUDED restent acceptées avec leur sens historique.
    Une proposition non confirmée reste une alerte distincte de l'état courant.
    ODS/ODG conserve la clé composite existante. Retour HTML, aucune écriture.
    Pagination sur les seuls identifiants avant chargement des JSON et tri stable
    sur projet/identifiant, sans calcul par ligne ni N+1.
    Origine utilise en SQL les compteurs de sources et confirmations du résultat
    courant, jamais les montants. Sans inventaire Sage complet, l'origine reste
    inconnue ; Toutes conserve ces groupes ainsi que les sources exclues.
    Origine et Type de pièce valent Toutes par défaut. Le type filtre côté
    serveur avant pagination, sans modifier les calculs ni étendre les droits.
    Département utilise les valeurs transcodifiées de la photographie campagne.
    Pôle utilise le même rattachement historisé, sans étendre les permissions.
    Les diagnostics sources orientent vers le canal projet dédié. Les anciens
    paramètres sage_missing restent acceptés pour les URL financières historiques.
    """
    campaign = Campaign.objects.filter(is_current=True).first()
    rows = global_controls_for(request.user).filter(campaign=campaign).filter(
        Q(odg_retired__isnull=True) | Q(odg_retired=False))
    projects = list(rows.order_by("project_code").values_list("project_code", flat=True).distinct())
    kinds = list(with_piece_type(rows).order_by("filter_piece_type").values_list("filter_piece_type", flat=True).distinct())
    # Les anciens favoris ODS/ODG continuent de sélectionner les deux types.
    chosen_types = selections(request.GET, "piece_type", list(dict.fromkeys([*kinds, "ODS/ODG"])))
    from .organization_cascade import cascade_filters
    rows, organization_menus, organization_context = cascade_filters(rows, campaign, request, projects)
    if chosen_types:
        selected_types = list(chosen_types)
        if "ODS/ODG" in selected_types and request.GET.get("piece_type_exact") != "1":
            selected_types.extend(["ODS", "ODG"])
        rows = with_piece_type(rows).filter(filter_piece_type__in=selected_types)
    states = [("EQUILIBRE", "Équilibré"), ("ECART", "Écart"), ("INDETERMINE", "À revoir"), ("EXCLU", "Exclu")]
    legacy = {"ANOMALY": ["ECART", "INDETERMINE"], "RECONCILED": ["EQUILIBRE"], "EXCLUDED": ["EXCLU"]}
    chosen = selections(request.GET, "control_state", [key for key, _ in states] + list(legacy), ("ECART", "INDETERMINE"))
    if chosen:
        condition = Q(financial_state__in=[value for value in chosen if value not in legacy])
        if "ANOMALY" in chosen:
            condition |= Q(financial_state__in=["ECART", "INDETERMINE"]) | Q(has_pending=True)
        if "RECONCILED" in chosen:
            condition |= Q(financial_state="EQUILIBRE", has_pending=False)
        if "EXCLUDED" in chosen:
            condition |= Q(financial_state="EXCLU", has_pending=False)
        rows = rows.filter(condition)
    chosen = list(dict.fromkeys(state for value in chosen for state in legacy.get(value, [value])))
    origins = [("atlas", "Atlas uniquement"), ("sage", "Sage uniquement"), ("both", "Présentes dans les deux")]
    origin = selections(request.GET, "origin", [key for key, _ in origins])
    if origin:
        from reconciliation_contract.sage_inventory import CAPABILITY
        if campaign is None or CAPABILITY not in campaign.metadata.get("capabilities", []):
            rows = rows.none()
        else:
            atlas_present = Q(result__atlas_count__gt=0) | Q(result__confirmed_allocations__0__isnull=False)
            sage_present = Q(result__sage_count__gt=0) & ~Q(current_state="EXCLU")
            # Des compteurs absents ne prouvent jamais l'absence d'une source.
            rows = rows.exclude(current_state="EXCLU").filter(
                result__atlas_count__isnull=False, result__sage_count__isnull=False).exclude(
                Q(result__atlas_count=None) | Q(result__sage_count=None))
            condition = Q(pk__in=[])
            if "atlas" in origin:
                condition |= atlas_present & ~sage_present
            if "sage" in origin:
                condition |= sage_present & ~atlas_present
            if "both" in origin:
                condition |= atlas_present & sage_present
            rows = rows.filter(condition)
    search = request.GET.get("q", "").strip()
    incomplete = selections(request.GET, "sage_missing", ["yes", "no"])
    if incomplete == ["yes"]:
        rows = rows.filter(sage_incomplete_count__gt=0)
    elif incomplete == ["no"]:
        rows = rows.filter(sage_incomplete_count=0)
    if search:
        rows = rows.filter(Q(project_code__icontains=search) | Q(result__identity__parts__2__icontains=search))
    from .column_filters import CONTROL_COLUMNS, apply_columns, column_context
    rows, column_states = apply_columns(rows, request, CONTROL_COLUMNS)
    shortcuts = []
    for value, label in (("", "Tous"), ("atlas", "Pièces dans Atlas uniquement"), ("sage", "Pièces dans SAGE uniquement"), ("both", "Pièces communes")):
        query = request.GET.copy()
        query.pop("page", None)
        query.setlist("origin", [value])
        shortcuts.append({"value": value, "label": label, "url": "?" + query.urlencode(),
                          "active": origin == ([value] if value else [])})
    rows = rows.order_by("project_code", "pk")
    page = Paginator(rows.values_list("pk", flat=True), 50).get_page(request.GET.get("page"))
    identifiers = list(page.object_list)
    controls = {row.pk: financial_result(row) for row in with_piece_type(global_controls_for(request.user).filter(pk__in=identifiers)).select_related('accounting')}
    page.object_list = [controls[pk] for pk in identifiers if pk in controls]
    return render(request, "reconciliation/global_controls.html", {"active_view": "controls", "control_channel": "financial", "campaign": campaign,
        **organization_context, **column_context(request, column_states), "origin_shortcuts": shortcuts,
        "page": page, "search": search,
        "filter_menus": [*organization_menus,
                         filter_menu("control_state", "État du contrôle", states, chosen),
                         filter_menu("piece_type", "Type de pièce", [(kind, "Type inconnu" if kind == "NA" else kind) for kind in kinds], chosen_types),
                         filter_menu("origin", "Origine", origins, origin)],
        "page_range": page.paginator.get_elided_page_range(page.number)})


@login_required
@require_GET
def global_control_detail(request, pk):
    """Présente les montants courant/initial et les sources autorisées du contrôle pk.

    Inventaire Atlas paginé, incluant les sources affectées manuellement à la clé.
    Les actions restent déléguées aux fiches existantes et services Lot 2. Une
    campagne historique est consultable sans toucher ses décisions. Retour HTML,
    404 hors portefeuille ; aucun calcul ou mutation lors de la consultation.
    Les deux tableaux sont paginés indépendamment. Les écritures Sage viennent
    de la clé du contrôle (ou de ses preuves historiques), jamais d'un montant.
    BAP et libellés sont des données de présentation ; aucun état n'est recalculé.
    Le diagnostic ODA préparé est joint en lecture seule, sans ajouter de décision.
    Les défauts source sont détaillés sur la page Atlas bornée, avec lien de recherche.
    """
    control = get_object_or_404(with_piece_type(global_controls_for(request.user)).select_related("accounting"), pk=pk)
    financial_result(control)
    if control.campaign.inventory_state != "FULL":
        from .reduced_views import unavailable
        return unavailable(control.campaign)
    assigned = ManualAllocation.objects.filter(entry__campaign=control.campaign, entry__control_key=control.key,
        active=True, link__active=True).values("link__inventory_id")
    related = ReviewControlContext.objects.filter(campaign=control.campaign, project_code=control.project_code,
        key=control.key).values("review__line__transaction__business_key")
    contributions = ControlContribution.objects.filter(control__campaign=control.campaign,
        control__key=control.key).values("line__transaction__business_key")
    rows = inventory_for(request.user).filter(campaign=control.campaign, present=True).filter(
        Q(control_key=control.key) | Q(pk__in=assigned) | Q(business_key__in=related) | Q(business_key__in=contributions)).order_by("source_id", "pk")
    from .column_filters import SOURCE_COLUMNS, apply_columns, column_context
    rows, column_states = apply_columns(rows, request, SOURCE_COLUMNS[:1])
    page = Paginator(rows.select_related("campaign", "adjustment", "inventory_match"), 25).get_page(request.GET.get("page"))
    from .presentation import inventory_baps
    atlas_rows = list(page.object_list)
    baps = inventory_baps(atlas_rows, control.campaign)
    for row in atlas_rows:
        from .business import retained_amount
        row.retained = retained_amount(row)
        row.atlas_bap = baps[row.pk]
        from .incomplete_accounting import missing_labels
        row.sage_missing_labels = missing_labels(row)
    page.object_list = atlas_rows
    legacy = control.campaign.controls.filter(key=control.key).first()
    from reconciliation_contract.sage_inventory import CAPABILITY
    if CAPABILITY in control.campaign.metadata.get("capabilities", []):
        sources = control.campaign.sage_inventory.filter(control_key=control.key,
            project_code=control.project_code).order_by("pk")
        sources, sage_states = apply_columns(sources, request, SOURCE_COLUMNS[1:])
        column_states.update(sage_states)
        sage_page = Paginator(sources, 25).get_page(request.GET.get("sage_page"))
        sage_page.object_list = [{**row.data["entry"], "bap": row.data.get("attributes", {}).get("Référence", "")}
                                for row in sage_page.object_list]
    else:
        sage_page = Paginator(legacy.data.get("entries", []) if legacy else [], 25).get_page(request.GET.get("sage_page"))
    from .models import SalaryContribution
    from .salary_actions import line_token
    generated = list(SalaryContribution.objects.filter(campaign=control.campaign,
        project_code=control.project_code, entry__control_key=control.key).select_related('line').order_by('pk'))
    for contribution in generated:
        contribution.token = line_token(contribution.line, control.campaign, contribution)
    from .financial_views import generation_candidates
    from .inventory_navigation import financial_navigation
    return_url = safe_return(request.GET.get("return", ""))
    return render(request, "reconciliation/global_control_detail.html", {"control": control, "page": page,
        "generated_contributions": generated,
        "can_generate": control.campaign.is_current and generation_candidates(control).exists(),
        **column_context(request, column_states),
        "legacy": legacy, "sage_page": sage_page,
        "sage_page_range": sage_page.paginator.get_elided_page_range(sage_page.number),
        "return_url": return_url, **financial_navigation(return_url),
        "page_range": page.paginator.get_elided_page_range(page.number)})
