"""Premier périmètre : lignes sans intervention ni dépendance, sans détachement."""

from time import monotonic

from django.db.models import Q

from .retention_plan import domain_revision


def inventory_models():
    from .models import CampaignInventory, CampaignSageEntry

    return (CampaignInventory, CampaignSageEntry)


def sql_blockers():
    from django.apps import apps
    from django.db import connection

    from .retention_plan import DOMAIN_APPS
    from .retention_sql import GATE_BODY

    edges = {
        (relation.related_model._meta.db_table, model._meta.db_table)
        for model in inventory_models()
        for relation in model._meta.related_objects
    }
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conrelid::regclass::text, confrelid::regclass::text, confdeltype, convalidated "
            "FROM pg_constraint WHERE contype='f' AND confrelid IN "
            "('reconciliation_campaigninventory'::regclass,'reconciliation_campaignsageentry'::regclass)"
        )
        if any(
            (source, target) not in edges or action not in ("a", "r") or not validated
            for source, target, action, validated in cursor.fetchall()
        ):
            return ["relation_sql_inconnue_ou_cascade_non_demontree"]
        expected = {
            model._meta.db_table
            for model in apps.get_models(include_auto_created=True)
            if model._meta.app_label in DOMAIN_APPS
        }
        cursor.execute(
            "SELECT c.relname,t.tgname,p.proname,p.prosrc,t.tgtype,t.tgenabled "
            "FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid "
            "JOIN pg_namespace n ON n.oid=c.relnamespace "
            "JOIN pg_proc p ON p.oid=t.tgfoid "
            "WHERE NOT t.tgisinternal AND n.nspname='public'"
        )
        guarded = set()
        for table, name, function, body, kind, enabled in cursor.fetchall():
            valid = (
                name == "retention_write_gate"
                and function == "reconciliation_retention_gate"
                and body == GATE_BODY
                and kind == 30
                and enabled == "O"
            )
            if valid:
                guarded.add(table)
            elif table in {model._meta.db_table for model in inventory_models()}:
                return ["trigger_inventaire_inconnu"]
        if not expected.issubset(guarded):
            return ["garde_sql_producteurs_absent_ou_modifie"]
    return []


def safe_rows(campaign, model, *, deadline):
    from .models import CampaignInventory, HistoryEvidence, HistorySource, LineReview

    query = model.objects.filter(campaign=campaign)
    # Toute FK connue, même nullable ou CASCADE, retient sa cible.
    for relation in model._meta.related_objects:
        query = query.exclude(
            pk__in=relation.related_model._base_manager.filter(
                **{relation.field.name + "__isnull": False}
            ).values(relation.field.attname)
        )
    if model is CampaignInventory:
        query = query.filter(business_version=0).exclude(
            business_key__in=LineReview.objects.values("transaction__business_key")
        )
    else:
        # Références JSON des projections : aucune preuve partagée n'est supprimée.
        used = set()
        for payload in HistorySource.objects.values_list("payload", flat=True).iterator(
            chunk_size=100
        ):
            if monotonic() > deadline:
                raise TimeoutError("Recherche des références interrompue")
            sage = payload.get("sage") if isinstance(payload, dict) else None
            if not isinstance(sage, dict):
                return model.objects.none()
            used.update(int(pk) for pk in sage if str(pk).isdecimal())
            if len(used) > 100000:
                raise ValueError("Références trop nombreuses pour le premier mode manuel")
        for payload in HistoryEvidence.objects.values_list("payload", flat=True).iterator(
            chunk_size=100
        ):
            if monotonic() > deadline:
                raise TimeoutError("Recherche des références de preuve interrompue")
            sage = payload.get("sage") if isinstance(payload, dict) else None
            rows = sage if isinstance(sage, list) else [sage] if isinstance(sage, dict) else []
            used.update(
                row["id"] for row in rows if isinstance(row, dict) and type(row.get("id")) is int
            )
        query = query.exclude(pk__in=used)
    return query.order_by("pk")


def preconditions(campaign):
    from imports_app.models import MatchingJob
    from maintenance.models import MaintenanceState

    from .models import Campaign

    reasons = []
    current = Campaign.objects.filter(is_current=True).first()
    if not current or Campaign.all_objects.filter(is_current=True).count() != 1:
        reasons.append("publication_courante_ambigue")
    elif current.pk == campaign.pk or current.pk < campaign.pk:
        reasons.append("campagne_courante_ou_posterieure")
    elif (
        not current.inventory_complete
        or not current.accounting_projects.exists()
        or current.accounting_projects.exclude(data__prepared=True).exists()
    ):
        reasons.append("publication_suivante_non_verifiee")
    else:
        from .retention import event_coverage, projection_coverage

        if not event_coverage(current)["complete"] or not projection_coverage(current)["complete"]:
            reasons.append("continuite_publication_suivante_incomplete")
        ancestor, seen = current, set()
        while ancestor and ancestor.pk not in seen and ancestor.pk != campaign.pk:
            seen.add(ancestor.pk)
            ancestor = ancestor.previous
        if not ancestor or ancestor.pk != campaign.pk:
            reasons.append("campagne_hors_chaine_courante")
    if not campaign.published or not campaign.inventory_complete:
        reasons.append("campagne_heritee_ou_publication_incomplete")
    if Campaign.all_objects.filter(published=False).exists():
        reasons.append("publication_en_preparation")
    if MatchingJob.objects.filter(
        Q(active=True) | ~Q(state__in=("SUCCESS", "DUPLICATE", "ABANDONED"))
    ).exists():
        reasons.append("import_actif_ou_reprenable")
    if not MaintenanceState.objects.filter(pk=1, state="ACTIVE").exists():
        reasons.append("maintenance_effective_requise")
    return reasons


def augment_plan(body, report, *, deadline):
    from .models import Campaign

    body["version"] = 2
    body["exact_deletion_scope"] = []
    body["candidate_rows"] = 0
    blockers = sql_blockers()
    for item in body["campaigns"]:
        campaign = Campaign.all_objects.get(pk=item["campaign_id"])
        source = next(r for r in report["campaigns"] if r["campaign_id"] == campaign.pk)
        reasons = preconditions(campaign) + list(blockers)
        if campaign.inventory_state != "FULL":
            reasons.append("campagne_deja_reduite_ou_en_cours")
        if not source["events"]["complete"] or not source["continuity"]["complete"]:
            reasons.append("dependances_historiques_incompletes_non_isolables")
        if body["selected_campaign_id"] != campaign.pk:
            reasons.append("campagne_non_selectionnee")
        models_by_table = {model._meta.db_table: model for model in inventory_models()}
        for family in item["families"]:
            model = models_by_table[family["table"]]
            candidates = (
                []
                if reasons
                else list(
                    safe_rows(campaign, model, deadline=deadline).values("pk", "project_code")[
                        :10001
                    ]
                )
            )
            if len(candidates) > 10000:
                raise ValueError("Périmètre manuel limité à 10000 lignes par table")
            count = len(candidates)
            family["candidate_rows"] = count
            family["blocked_rows"] = family["rows"] - count if not item["is_current"] else 0
            family["retained_rows"] = family["rows"] if item["is_current"] else 0
            family["indeterminate_rows"] = 0
            if report["status"] == "indéterminé":
                family["blocked_rows"] = family["retained_rows"] = 0
                family["indeterminate_rows"] = family["rows"]
            family["reasons"] = reasons or ["relations_et_interventions_conservees"]
            family["estimated_candidate_bytes"] = 0
            if candidates:
                body["exact_deletion_scope"].append(
                    {
                        "table": model._meta.db_table,
                        "campaign_id": campaign.pk,
                        "identities": candidates,
                    }
                )
            body["candidate_rows"] += count
            original = next(row for row in source["families"] if row["table"] == family["table"])
            original.update(
                {
                    key: family[key]
                    for key in (
                        "candidate_rows",
                        "blocked_rows",
                        "retained_rows",
                        "indeterminate_rows",
                        "reasons",
                    )
                }
            )
            if count:
                original["status"] = "candidats partiels au nettoyage manuel"
        if any(family["candidate_rows"] for family in item["families"]):
            source["status"] = "candidats partiels au nettoyage manuel"
            source["reasons"] = ["interventions_et_dependances_conservees"]
        if body["selected_campaign_id"] == campaign.pk:
            blockers.extend(reasons)
    if body["selected_campaign_id"] is None:
        blockers.append("campagne_explicitement_requise")
    if not body["target"]["environment_configured"]:
        blockers.append("environnement_non_identifie")
    if not body["candidate_rows"]:
        blockers.append("aucun_candidat_sur")
    body["write_blockers"] = list(dict.fromkeys(blockers))
    body["writer_ready"] = not blockers
    body["deletion_authorized"] = False  # Simulation ne vaut jamais autorisation.
    body["protected_revision_sha256"] = (
        domain_revision(deadline=deadline, protected_campaign=body["selected_campaign_id"])
        if body["selected_campaign_id"] is not None
        else None
    )
    body["perimeter"] = "partiel_sans_intervention_ni_relation"
    if body["selected_campaign_id"] is not None:
        selected = Campaign.all_objects.get(pk=body["selected_campaign_id"])
        body["project_codes"] = sorted(
            set(selected.inventory.values_list("project_code", flat=True))
            | set(selected.sage_inventory.values_list("project_code", flat=True))
        )
    return body
