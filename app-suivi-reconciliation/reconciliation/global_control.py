"""API interne du contrôle global ; aucune tâche permanente ni déclencheur de validation."""

from collections import OrderedDict, defaultdict
from decimal import Decimal
from itertools import islice
from typing import Iterable, Iterator

from django.core.exceptions import ValidationError
from django.db import connection
from django.db.models import Exists, OuterRef
from imports_app.metrics import count as metric_count, phase
from reconciliation_contract import ODS, control_identity, digest, money
from reconciliation_contract.sage_inventory import CAPABILITY, consolidate, ods_scope
from reconciliation_contract.ods_party import party_context

from .models import CampaignGlobalControl, CampaignReview, ControlContribution


def _key_batches(key_stream):
    """Chronomètre aussi les FETCH du curseur, absents du temps SQL execute."""
    while True:
        with phase("global_control_key_selection"):
            batch = list(islice(key_stream, 100))
        if not batch:
            return
        metric_count("global_control_batches")
        metric_count("global_control_keys", len(batch))
        yield batch


def _write_controls(campaign, batch):
    from .incomplete_accounting import control_counts

    with phase("global_control_incomplete_counts"):
        counts = control_counts(campaign, [row.key for row in batch])
        for row in batch:
            row.sage_incomplete_count = counts.get(row.key, 0)
    with phase("global_control_writes"):
        CampaignGlobalControl.objects.bulk_create(batch, batch_size=500)
    metric_count("global_control_written", len(batch))


def residual_control_keys(campaign):
    """Clés absentes des preuves, via anti-jointures indexées et sans cache RAM.

    NOT IN peut matérialiser puis relire toutes les preuves pour chaque source
    lorsque leur hachage dépasse work_mem. EXISTS conserve la corrélation sur
    l'index unique (campaign, key), sur PostgreSQL comme sur SQLite. Ces deux
    colonnes et control_key sont non nulles : la sémantique reste identique.
    """
    stored = campaign.global_controls.filter(key=OuterRef("control_key"))
    sage = campaign.sage_inventory.filter(~Exists(stored)).values_list("control_key", flat=True)
    atlas = campaign.inventory.filter(present=True, data__bap_status="Comptabilisé").filter(
        ~Exists(stored)).values_list("control_key", flat=True)
    return sage.union(atlas).order_by("control_key")


@party_context()
def campaign_controls(campaign, *, keys: Iterable[str] | None = None, excluded_keys=()) -> Iterator[dict]:
    """Retourne en flux les contrôles actuels d'une campagne ou des `keys` ciblées.

    Lève ValidationError si l'ancien fichier n'a pas l'inventaire Sage. Lit au
    plus cent groupes par lot, jamais tout l'inventaire ; les grosses pièces
    occupent la mémoire de leur lot. Les campagnes closes utilisent leurs
    décisions photographiées ; les campagnes courantes vérifient aussi la
    fraîcheur applicative. Aucun écrit ni effet sur une validation utilisateur.
    Le Lot 2 projette les corrections et liens de campagne puis appelle cette
    API sous verrou Campaign ; seules les clés demandées sont recalculées et
    les sources/diagnostics initiaux restent immuables.
    La politique confirmed-exact-v2 transmet uniquement les tolérances individuelles
    déjà vérifiées aux nouvelles affectations Confirmé manuelles et Exact collectives.
    """
    if CAPABILITY not in campaign.metadata.get("capabilities", []):
        raise ValidationError("Contrôle global indisponible pour cette campagne")
    sage_keys = campaign.sage_inventory.values_list("control_key", flat=True)
    atlas_keys = campaign.inventory.filter(present=True, data__bap_status="Comptabilisé").values_list("control_key", flat=True)
    key_stream = iter(keys) if keys is not None else sage_keys.union(atlas_keys).order_by(
        "control_key").iterator(chunk_size=100)
    if excluded_keys:
        key_stream = filter(lambda key: key not in excluded_keys, key_stream)
    # These source columns are immutable within a campaign. Only cache this
    # project-level fact, never mutable allocations, corrections or ODS counts.
    uncertain_cache = OrderedDict()
    for batch in _key_batches(key_stream):
        sage, atlas, allocations = defaultdict(list), defaultdict(list), defaultdict(list)
        with phase("global_control_source_reads"):
            for key, data in campaign.sage_inventory.filter(control_key__in=batch).values_list("control_key", "data").iterator(chunk_size=500):
                sage[key].append(data)
            for key, data in campaign.inventory.filter(control_key__in=batch, present=True, data__bap_status="Comptabilisé").values_list("control_key", "data").iterator(chunk_size=500):
                atlas[key].append(data)
        from django.db.models import Count, Q
        with phase("global_control_ods_aggregations"):
            scopes = {ods_scope(r["entry"], sage=True) for rows in sage.values() for r in rows}
            scopes.update(ods_scope(a) for sources in atlas.values() for a in sources)
            scopes.discard("")
            sage_counts = dict(campaign.sage_inventory.filter(ods_scope__in=scopes).values("ods_scope").annotate(n=Count("pk")).values_list("ods_scope", "n"))
            atlas_counts = dict(campaign.inventory.filter(ods_scope__in=scopes, present=True, data__bap_status="Comptabilisé").exclude(
                adjustment__active=True, adjustment__reason="DUPLICATE").values("ods_scope").annotate(n=Count("pk")).values_list("ods_scope", "n"))
        with phase("global_control_project_quality"):
            projects = {r["entry"]["project_code"] for rows in sage.values() for r in rows}
            projects.update(a["project_code"] for sources in atlas.values() for a in sources)
            uncertain = {project for project in projects if uncertain_cache.get(project, False)}
            missing_projects = projects - uncertain_cache.keys()
            for project in sorted(projects - missing_projects):
                uncertain_cache.move_to_end(project)
            if missing_projects:
                missing_uncertain = set(campaign.sage_inventory.filter(
                    project_code__in=missing_projects
                ).filter(Q(fiscal_year__isnull=True) | Q(document="")).values_list(
                    "project_code", flat=True).distinct())
                uncertain.update(missing_uncertain)
                for project in sorted(missing_projects):
                    uncertain_cache[project] = project in missing_uncertain
                    if len(uncertain_cache) > 1000:
                        uncertain_cache.popitem(last=False)
        with phase("global_control_contribution_reads"):
            contributions = list(ControlContribution.objects.filter(control__campaign=campaign, control__key__in=batch).select_related(
                "control", "line__transaction__project", "line__group", "line__campaign"))
            frozen = {r.line_id: r for r in CampaignReview.objects.filter(campaign=campaign, line_id__in=[c.line_id for c in contributions])}
            # Une ligne répartie entre pièces n'est admise que si toutes ses
            # contributions totalisent son montant effectif validé.
            totals = defaultdict(lambda: Decimal(0))
            for line_id, amount in ControlContribution.objects.filter(control__campaign=campaign, line_id__in=frozen).values_list("line_id", "amount").iterator(chunk_size=500):
                totals[line_id] += amount
        from .review import is_current
        with phase("global_control_contribution_validation"):
            invalid = set()
            for contribution in contributions:
                review = frozen.get(contribution.line_id)
                decision = review.decision if review else {}
                resolved = decision.get("effective", {})
                current = decision.get("current", False)
                if campaign.is_current:
                    current = (current and contribution.line.campaign_id == campaign.pk
                               and contribution.line.state == "VALIDATED" and is_current(contribution.line))
                valid = decision.get("state") == "VALIDATED" and current
                if valid and money(resolved.get("amount")) != totals.get(contribution.line_id):
                    invalid.add(contribution.control.key)
                allocations[contribution.control.key].append({
                    "line_key": str(contribution.line_id), "amount": str(contribution.amount),
                    "refs": contribution.entries, "validated": decision.get("state") == "VALIDATED",
                    "partial_validated": decision.get("validation_source") == "MANUAL" and len(contribution.entries) == 1,
                    **({"individual_tolerance_verified": True} if (campaign.metadata.get("validation_policy") == "confirmed-exact-v2"
                        and (decision.get("automatic_assignment", {}).get("kind") == "EXACT_GROUP"
                             or contribution.line.group.rule == "MATCH_CONFIRMED_ATLAS" and decision.get("validation_source") == "MANUAL"
                             and not decision.get("manual_assignment"))) else {}),
                    "current": current, "source_status": review.source.get("bap_status") if review else None})
        identities = {key: control_identity(sage[key][0]["entry"], sage=True) if sage[key] else control_identity(atlas[key][0])
                      for key in batch if sage[key] or atlas[key]}
        from .business_calculation import business_inputs
        with phase("global_control_business_inputs"):
            business_reasons, provenance = business_inputs(campaign, batch, atlas, allocations, contributions, frozen)
        stored = {}
        # Une clé ciblée peut avoir perdu ses sources après réaffectation ODG/ODS.
        # Son identité initiale permet de publier son retrait, sans effacer l'audit.
        if keys is not None or campaign.metadata.get("odg_policy"):
            with phase("global_control_stored_reads"):
                stored = {c.key: c.current_data or c.data for c in campaign.global_controls.filter(key__in=batch)}
                for key, previous in stored.items():
                    identities.setdefault(key, previous["identity"])
        summary = campaign.metadata.get("load_quality", {})
        for key in batch:
            rows, sources = sage[key], atlas[key]
            if key not in identities:
                continue
            identity = identities[key]
            reasons = list(business_reasons[key])
            previous = stored.get(key, {})
            if (previous.get("odg") and not previous.get("odg_released")
                    and (sources or rows or allocations[key])):
                from .odg import group_result
                with phase("global_control_calculation"):
                    result = group_result(previous["odg"], sources, rows, allocations[key], reasons)
                yield result
                continue
            manual_ods = (identity["strategy"] == ODS and any(p.get("manual_link") and p.get("current") for p in provenance[key])
                          and all(a.get("manual_inventory_link") for a in sources)
                          and all(a.get("manual_inventory") for a in allocations[key]))
            if identity["parts"][0] in uncertain:
                reasons.append("Identités Sage incomplètes dans le projet")
            if (identity["strategy"] == ODS and not identity["parts"][-1] and not manual_ods
                    and (rows or sources)):
                scope = ods_scope(rows[0]["entry"], sage=True) if rows else ods_scope(sources[0])
                if sage_counts.get(scope, 0) != 1 or atlas_counts.get(scope, 0) != 1:
                    reasons.append("Candidats concurrents ODS/ODG sur projet/exercice/tiers")
            if key in invalid:
                reasons.append("Somme des affectations différente du montant effectif validé")
            if summary.get("atlas", {}).get("conflicting_ids", 0):
                reasons.append("Conflits d'identité Atlas dans l'extraction")
            if summary.get("sage", {}).get("invalid_accounting_dates", 0):
                reasons.append("Dates Sage invalides : périmètre incomplet")
            with phase("global_control_calculation"):
                data = consolidate(identity, sources, rows, allocations[key],
                                   amount_field=campaign.metadata["amount_field"],
                                   tolerance=campaign.metadata["tolerance"], scope_reasons=reasons, manual_ods=manual_ods)
            if provenance[key]:
                data.pop("signature")
                data["business_provenance"] = provenance[key]
                data["auto_validated"] = False
                data["signature"] = digest(data)
            if not sources and not rows and not allocations[key]:
                data.pop("signature", None)
                data["odg_retired"] = True
                if previous.get("odg_released"):
                    data["odg_released"] = True
                data["signature"] = digest(data)
            if previous.get("odg_trace") and not data.get("auto_validated"):
                data.pop("signature", None)
                data["odg_trace"] = previous["odg_trace"]
                data["signature"] = digest(data)
            yield data


def initialize_controls(campaign, *, progress=None, defer_odg=False) -> None:
    """Persiste le calcul initial en lots de 500 dans la transaction d'import.

    Appelé après auto-validations et reports existants ; une erreur annule la
    publication entière. Les recalculs futurs utilisent campaign_controls sans
    remplacer ces preuves initiales ni réécrire une campagne antérieure.
    Les compteurs de diagnostic sont chargés par lot, sans recherche de candidats.
    defer_odg réserve les clés ODG dédiées à leur composition finale ; les clés
    standard et partagées restent disponibles pour les reprises de décisions.
    Les contrôles déjà matérialisés ne sont jamais remplacés.
    """
    batch, count = [], 0
    has_controls = campaign.global_controls.exists()
    keys = None
    if has_controls:
        # La session d'import voit les preuves du premier passage et de la
        # cascade, encore non commitées. L'autovacuum ne peut pas les analyser.
        # Actualiser avant de planifier l'anti-jointure, pas seulement après.
        if connection.vendor == "postgresql":
            from .import_statistics import analyze_import_tables

            with phase("global_control_residual_statistics"):
                analyze_import_tables((CampaignGlobalControl, campaign.global_controls.count()))
        # Le second passage complète les seules clés résiduelles. Ne pas
        # requalifier tous les contrôles standard pour les ignorer ensuite.
        keys = residual_control_keys(campaign).iterator(chunk_size=100)
    deferred = set()
    with phase("global_control_deferred_selection"):
        if defer_odg and campaign.metadata.get("amount_field") == "total_sage_charges":
            from django.db.models import Q
            a = campaign.inventory.filter(present=True)
            a_odg = Q(data__bap_status="Comptabilisé", data__sage_document_number__startswith="ODG")
            s = campaign.sage_inventory.all()
            s_odg = (Q(document__startswith="ODG") | Q(data__entry__journal="ODG")) & ~Q(document__startswith="ODS")
            deferred = set(a.filter(a_odg).values_list("control_key", flat=True))
            deferred.update(s.filter(s_odg).values_list("control_key", flat=True))
            deferred.difference_update(a.exclude(a_odg).values_list("control_key", flat=True))
            deferred.difference_update(s.exclude(s_odg).values_list("control_key", flat=True))
    for data in campaign_controls(campaign, keys=keys, excluded_keys=deferred):
        batch.append(CampaignGlobalControl(campaign=campaign, key=data["key"],
                     project_code=data["identity"]["parts"][0], state=data["state"], data=data,
                     current_state=data["state"], has_pending=False))
        count += 1
        if len(batch) == 500:
            _write_controls(campaign, batch)
            batch.clear()
            if progress:
                progress("Contrôles globaux préparés", count)
    if batch:
        _write_controls(campaign, batch)
