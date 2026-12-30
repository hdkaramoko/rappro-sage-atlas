"""Publication atomique des campagnes et report explicable des décisions.

La projection courante reste compatible avec les écrans métier. Les photographies
conservent leurs propres sources et preuves : aucune lecture historique ne dépend
des valeurs mutables de ReconciliationTransaction ou ReviewGroup.
"""

import hashlib
import json
import time
from decimal import Decimal, InvalidOperation
from itertools import islice

from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef
from reconciliation_contract.atlas_context import ATLAS_CONTEXT, context_number
from reconciliation_contract.ods_party import POLICY as ODS_PARTY_POLICY, party_context

from imports_app.services import build_business_key
from imports_app.metrics import measured, phase
from .history import history_batch
from imports_app.metrics import count as metric_count
from projects.models import Project

from .models import (
    Campaign,
    CampaignGroup,
    CampaignInventory,
    CampaignReview,
    LineReview,
    ReviewEvent,
)
from .review import effective, is_current, signature, source_snapshot
from .control_index import suspend_indexing

INVENTORY = {
    "Code projet": "project_code",
    "Année": "fiscal_year",
    "Id": "source_id",
    "Statut BAP": "bap_status",
    "Total charges projet (€)": "total_project_charges",
    "Total charges SAGE (€)": "total_sage_charges",
    "N° pièce SAGE": "sage_document_number",
    "Date comptable": "accounting_date",
}
LABELS = {**{value: key for key, value in {**INVENTORY, **ATLAS_CONTEXT}.items()},
          "sage_label": "Libellé SAGE dans Atlas"}
BATCH_SIZE = 500


def synchronize_inventory_projects(campaign, *, cache_limit=None, sage=False):
    """Complète Project depuis l'inventaire chargé et retourne le cache par code.

    Lit les codes Atlas normalisés distincts (ou Sage avec sage=True), par lots bornés, puis
    crée les absents avec le libellé de repli existant. Ne modifie ni projets
    existants ni portefeuilles. L'appel appartient à la transaction d'import :
    toute erreur ultérieure annule aussi ces créations. Une violation d'unicité
    est propagée, sans ignorer d'autres erreurs SQLite ou PostgreSQL.
    """
    source = campaign.sage_inventory.exclude(project_code="") if sage else campaign.inventory.filter(present=True)
    codes = source.order_by("project_code").values_list(
        "project_code", flat=True
    ).distinct().iterator(chunk_size=BATCH_SIZE)
    projects = {}
    while batch := list(islice(codes, BATCH_SIZE)):
        existing = Project.objects.in_bulk(batch, field_name="code")
        missing = [code for code in batch if code not in existing]
        if missing:
            Project.objects.bulk_create(
                [Project(code=code, label="Projet importé") for code in missing],
                batch_size=BATCH_SIZE,
            )
            # Relire garantit des identités persistées sans dépendre du support
            # de RETURNING par le moteur et évite les lectures par proposition.
            existing.update(Project.objects.in_bulk(missing, field_name="code"))
        if cache_limit and len(projects) + len(existing) > cache_limit:
            projects.clear()
        projects.update(existing)
    return projects


def json_data(value):
    """Convertit dates et Decimal en valeurs JSON pour une photographie portable."""
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder, ensure_ascii=False))


def digest(value):
    """Calcule une empreinte déterministe des données métier sérialisables."""
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def stable_evidence(evidence):
    """Les numéros techniques des candidats et l'ordre source ne sont pas une preuve métier."""
    return sorted(
        [
            sorted(candidate.get("rows", []), key=lambda row: json.dumps(row, sort_keys=True))
            for candidate in evidence
        ],
        key=lambda rows: json.dumps(rows, sort_keys=True),
    )


def normalize_inventory(raw, *, extended=False, ods_label_policy=None):
    """Normalise la photographie Atlas sans créer de transaction hors matching.

    Libellé SAGE est facultatif pour l'ancien format, obligatoire comme colonne
    pour la nouvelle politique ODS (une valeur vide reste autorisée et signalée
    dans le diagnostic). Les deux libellés sont séparés ; aucune source réécrite.
    Retourne le dictionnaire canonique ; ValidationError si schéma incomplet.
    Le BAP optionnel est conservé comme donnée de présentation, sans modifier
    les clés de contrôle ni les montants comptables historiques.
    """
    if not isinstance(raw, dict) or not set(INVENTORY).issubset(raw):
        raise ValidationError(
            "Inventaire incomplet : les huit champs sont obligatoires (valeurs nulles admises)."
        )
    data = {field: raw[column] for column, field in INVENTORY.items()}
    try:
        data.update(
            {field: context_number(raw.get(column)) for column, field in ATLAS_CONTEXT.items()}
        )
    except ValueError as exc:
        raise ValidationError(f"Contexte Atlas invalide : {exc}") from exc
    if extended:
        from reconciliation_contract import EXTRA_INVENTORY

        if not set(EXTRA_INVENTORY).issubset(raw):
            raise ValidationError("Inventaire v3 incomplet : tiers, libellé et devise requis")
        data.update({field: str(raw[column] or "") for column, field in EXTRA_INVENTORY.items()})
        if ods_label_policy and "Libellé SAGE" not in raw:
            raise ValidationError("Inventaire ODS incomplet : colonne Libellé SAGE requise")
        if "Libellé SAGE" in raw:
            data["sage_label"] = str(raw["Libellé SAGE"] or "")
        if "N° BAP (SAGE)" in raw:
            data["display_bap"] = str(raw["N° BAP (SAGE)"] or "").strip()
    for field in ("project_code", "source_id", "bap_status", "sage_document_number"):
        data[field] = str(data[field] or "").strip()
    data["project_code"] = data["project_code"].upper()
    if (
        not data["project_code"]
        or not data["source_id"]
        or len(data["source_id"]) > 120
        or len(data["project_code"]) > 100
    ):
        raise ValidationError("Projet ou Id invalide dans l'inventaire")
    try:
        year = Decimal(str(data["fiscal_year"]))
        if not year.is_finite() or year != int(year) or not 2000 <= year <= 2200:
            raise ValueError
        data["fiscal_year"] = int(year)
        for field in ("total_project_charges", "total_sage_charges"):
            value = data[field]
            if value is None or value == "":
                data[field] = None
            else:
                number = Decimal(str(value))
                if not number.is_finite() or abs(number) >= Decimal("1e16"):
                    raise ValueError
                data[field] = format(number.quantize(Decimal("0.01")), "f")
        if data["accounting_date"]:
            from datetime import date

            data["accounting_date"] = date.fromisoformat(
                str(data["accounting_date"])[:10]
            ).isoformat()
        else:
            data["accounting_date"] = None
    except (ValueError, TypeError, InvalidOperation, OverflowError) as exc:
        raise ValidationError("Année, montant ou date invalide dans l'inventaire") from exc
    return data


def inventory_key(data):
    """Construit l’identité stable projet, Id Atlas et exercice."""
    return build_business_key(data["project_code"], data["source_id"], data["fiscal_year"])


def descriptive_inventory(payload, data, header):
    """Valide le complément hors données métier ; transit jusqu'à insert_inventory."""
    from reconciliation_contract.jdd_source import FIELD, validate_manifest, validate_complement
    try:
        availability = validate_manifest(header)
        value = validate_complement(payload.get(FIELD), data, availability)
        if FIELD in payload and availability is None:
            raise ValueError("Complément JDD sans manifeste")
    except (ValueError, TypeError) as exc:
        raise ValidationError(str(exc)) from exc
    return {**data, "_jdd_source": value}


def insert_inventory(campaign, rows):
    """Insère `rows`, lot de dictionnaires Atlas normalisés, dans `campaign`.

    Compare les clés métier au précédent inventaire par une requête de lot,
    puis insère les photographies et leurs clés standard/composites indexées.
    La portée ODS sans libellé sert au contrôle d'unicité bilatérale du lot 1.
    Retourne None ; ValidationError sur identité répétée annule l'import parent.
    Matérialise aussi le diagnostic source des informations Sage manquantes.
    """
    from reconciliation_contract import control_identity
    from reconciliation_contract import digest as control_digest
    from reconciliation_contract.sage_inventory import ods_scope

    keys = [inventory_key(data) for data in rows]
    metric_count("inventory_rows_seen", len(keys))
    previous = {}
    with phase("inventory_previous_read"):
        if campaign.previous_id:
            from .history_sources import previous_observations
            previous = previous_observations(campaign.previous, keys)
    from .incomplete_accounting import missing_mask
    records = []
    with phase("inventory_compare"):
        for data, key in zip(rows, keys, strict=True):
            stored = data.get("_jdd_source", {})
            data = {name: value for name, value in data.items() if name != "_jdd_source"}
            old = previous.get(key)
            differences = {
                name: {"before": old.data.get(name), "after": value}
                for name, value in data.items()
                if old and old.data.get(name) != value
            }
            change = (
                "NEW"
                if old is None
                else "RETURNED"
                if not old.present
                else "CHANGED"
                if differences
                else "UNCHANGED"
            )
            records.append(
                CampaignInventory(
                    campaign=campaign,
                    business_key=key,
                    project_code=data["project_code"],
                    source_id=data["source_id"],
                    fiscal_year=data["fiscal_year"],
                    data=data,
                    jdd_source=stored,
                    sage_missing_mask=missing_mask(data, data["fiscal_year"]),
                    control_key=control_digest(control_identity(data))
                    if campaign.metadata.get("schema_version") == 3
                    else "",
                    ods_scope=ods_scope(data),
                    change=change,
                    differences=differences,
                )
            )
    try:
        with phase("inventory_insert"), transaction.atomic():
            CampaignInventory.objects.bulk_create(records, batch_size=BATCH_SIZE)
    except IntegrityError as exc:
        raise ValidationError("Identifiant Atlas répété dans l'inventaire") from exc
    metric_count("inventory_rows_inserted", len(records))
    metric_count("inventory_batches_inserted", int(bool(records)))


def group_snapshot(group):
    """Photographie une proposition moteur sans la décision utilisateur."""
    return json_data(
        {
            "key": group.key,
            "rule": group.rule,
            "match_status": group.match_status,
            "sage_total": group.sage_total,
            "evidence": group.evidence,
        }
    )


def source_record(line):
    """Conserve les champs sources indépendamment de la projection courante."""
    data = {
        field.name: getattr(line.transaction, field.name)
        for field in line.transaction._meta.fields
        if not field.is_relation
    }
    data["project_code"] = line.transaction.project.code
    data = {
        key: (context_number(value) if key in ATLAS_CONTEXT.values() else format(value, ".2f"))
        if isinstance(value, Decimal)
        else value
        for key, value in data.items()
    }
    return json_data(data)


def decision_record(line):
    """Photographie JSON de la décision, ses versions et références réelles.

    `line` fournit sources et relations ; les montants EUR restent décimaux.
    Inclut la correction et le lien manuel de campagne sans fabriquer de preuve
    moteur. Lecture SQL éventuelle des allocations, aucun écrit.
    """
    from .business import manual_link_snapshot
    return json_data(
        {
            "validation_source": line.validation_source,
            "auto_validation_rule": line.auto_validation_rule,
            "state": line.state,
            "values": line.values,
            "manual_assignment": line.manual_assignment,
            "automatic_assignment": line.automatic_assignment,
            "adjustment_version": line.adjustment_version,
            "inventory_link": manual_link_snapshot(line.inventory_link) if line.inventory_link_id else None,
            "multiple_context": line.multiple_context,
            "multiple_diagnostic": line.multiple_diagnostic,
            "comment": line.comment,
            "version": line.version,
            "source_signature": line.source_signature,
            "current": is_current(line),
            "effective": effective(line),
            "actor": str(line.updated_by) if line.updated_by_id else "",
            "actor_id": line.updated_by_id,
            "updated_at": line.updated_at,
            "validated_at": line.validated_at.isoformat() if line.validated_at else None,
            "origin_id": line.validation_origin_id,
            "origin_name": line.validation_origin.name if line.validation_origin_id else "",
        }
    )


def save_decision_snapshot(line):
    """Met à jour le snapshot courant et son index de consultation dans la transaction métier.

    Aucun état historique n'est rejoué. L'import suspend l'indexage unitaire et
    extrait les contextes finaux en une passe avant publication.
    """
    if line.campaign_id:
        decision = decision_record(line)
        CampaignReview.objects.filter(campaign_id=line.campaign_id, line=line).update(
            decision=decision
        )
        from .control_index import indexing_suspended, sync_review
        if not indexing_suspended.get():
            review = CampaignReview.objects.filter(campaign_id=line.campaign_id, line=line).select_related("project").first()
            if review:
                sync_review(review)


def archive_legacy(scope):
    """Préserve l'état existant, sans inventer l'inventaire complet des anciens fichiers."""
    if not LineReview.objects.exists():
        return None
    campaign = Campaign.objects.create(
        name="État antérieur à la gestion des campagnes",
        scope=scope,
        inventory_complete=False,
        is_current=True,
    )
    from itertools import groupby

    lines = LineReview.objects.select_related(
        "transaction__project", "group", "updated_by"
    ).order_by("group_id", "pk")
    for _, entries in groupby(lines.iterator(chunk_size=500), key=lambda line: line.group_id):
        members = list(entries)
        current = {line.pk: is_current(line) for line in members}
        group = members[0].group
        group.context_signature = digest(
            sorted(
                [source_snapshot(line)["atlas"] for line in members],
                key=lambda item: json.dumps(item, sort_keys=True),
            )
        )
        group.save(update_fields=["context_signature"])
        frozen = CampaignGroup.objects.create(
            campaign=campaign, key=group.key, data=group_snapshot(group)
        )
        for line in members:
            line.group = group
            line.campaign = campaign
            if current[line.pk]:
                line.source_signature = signature(line)
            if line.state == "VALIDATED":
                line.validated_at = line.validated_at or line.updated_at
                line.validation_origin = campaign
            line.save(
                update_fields=["campaign", "validated_at", "validation_origin", "source_signature"]
            )
            CampaignReview.objects.create(
                campaign=campaign,
                line=line,
                group=frozen,
                project=line.transaction.project,
                source=source_record(line),
                decision=decision_record(line),
                fingerprint=signature(line),
            )
    ReviewEvent.objects.filter(campaign__isnull=True).update(campaign=campaign)
    return campaign


@measured("inventory_absences")
def add_absences(campaign, *, progress=None):
    """Conserve les lignes absentes comme observations historiques non présentes."""
    if not campaign.previous_id or not campaign.previous.inventory_complete:
        return
    progress = progress or (lambda *args, **kwargs: None)
    started = time.monotonic()
    progress("Recherche des observations absentes", 0)
    current = campaign.inventory.filter(present=True, business_key=OuterRef("business_key"))
    from .models import HistoryCoverage, HistorySource
    coverage = HistoryCoverage.objects.filter(campaign=campaign.previous, complete=True).first()
    historical = HistorySource.objects.filter(campaign=campaign.previous)
    from .history_content import InvalidHistory, inventory_row, resolved_batches
    def valid_observations():
        try:
            for records, proofs in resolved_batches(historical):
                for record in records:
                    inventory_row(record, proofs)
            return True
        except (InvalidHistory, KeyError, ValueError, TypeError):
            return False
    if (coverage and historical.count() == coverage.inventory_count
            and valid_observations()):
        def missing_observations():
            for records, proofs in resolved_batches(historical.filter(~Exists(current))):
                for record in records:
                    old = inventory_row(record, proofs)
                    yield {k: old[k] for k in (
                        'business_key', 'project_code', 'source_id', 'fiscal_year', 'data')}
        missing_rows = missing_observations()
    else:
        missing = CampaignInventory.objects.filter(campaign_id=campaign.previous_id).filter(
            ~Exists(current)
        ).values("business_key", "project_code", "source_id", "fiscal_year", "data")
        missing_rows = missing.iterator(chunk_size=BATCH_SIZE)
    batch = []
    inserted = 0
    first_batch = True
    for old in missing_rows:
        if first_batch:
            progress("Observations absentes en cours", 0,
                     first_batch_seconds=round(time.monotonic() - started, 3))
            first_batch = False
        batch.append(
            CampaignInventory(
                campaign=campaign,
                **old,
                present=False,
                change="ABSENT",
            )
        )
        if len(batch) == BATCH_SIZE:
            CampaignInventory.objects.bulk_create(batch, batch_size=BATCH_SIZE)
            inserted += len(batch)
            progress("Observations absentes en cours", inserted)
            batch = []
    if batch:
        CampaignInventory.objects.bulk_create(batch, batch_size=BATCH_SIZE)
        inserted += len(batch)
    progress("Observations absentes préparées", inserted,
             seconds=round(time.monotonic() - started, 3))
    metric_count("inventory_absent_rows_written", inserted)
    metric_count("inventory_absent_batches", (inserted + BATCH_SIZE - 1) // BATCH_SIZE)


@party_context()
@suspend_indexing()
@measured("campaign_publication")
@history_batch
def import_campaign(header, stream, *, job=None, progress=None, prepared=None):
    """Importe `header` et l'itérateur JSONL `stream` dans la transaction parente.

    Exige le contrat v3 avec plans ODG v1. La capacité sage_inventory_v1
    ajoute une photographie Sage par lots de 500 et une empreinte du flux
    normalisé UTF-8 avant la fin de fichier. `job`/`progress` conservent le
    suivi asynchrone existant. Retourne le nombre de propositions. Toute
    ValidationError annule les écritures et conserve la publication précédente.
    Initialise les contrôles globaux après les validations applicatives sans
    modifier la cascade, les décisions historiques ou les sources Atlas.
    Les projections Lot 2 sont d'abord invalidées, puis reprises après le calcul
    initial uniquement sur sources identiques, uniques et capacités compatibles.
    Sinon une proposition auditée attend confirmation. Les hooks ciblés sont
    suspendus pendant les auto-validations initiales, avant le calcul initial.
    La politique ods_label_policy exige Libellé SAGE pour les nouveaux flux ;
    son absence conserve le contrat historique sans réécrire les campagnes.
    La politique de seuil résiduel conserve les bases monétaires exactes en
    preuves JSON séparées des projections comptables et les intègre au contexte
    de fraîcheur des seuls recours. Une preuve incohérente annule l'import.
    Prépare les agrégats après les décisions et reports, sauf dans la copie
    privée SQLite qui les prépare après commit et statistiques, avant publication.
    La maintenance directe est enregistrée après commit et disparaît sur rollback.
    Les départements optionnels sont validés avant écriture et historisés par
    lots sur la campagne, sans enrichir les sources ni les permissions.
    Le pôle et sa source sont conservés dans la même photographie ; l'absence
    historique de ces champs prend Hors DP sans rejouer les décisions.
    L'historique BAP optionnel est stocké à part après l'inventaire : ses champs
    ne déclenchent ni différences Atlas, ni invalidation des décisions reportées.
    Après chargement de l'inventaire Atlas et avant les propositions, complète
    le référentiel Project par lots ; toute erreur du flux annule ces créations.
    """
    from .multiple_import import import_control_batch
    from .review_import import upsert_group
    from .sage_import import insert_sage_batch, validate_capabilities

    sage_enabled = validate_capabilities(header)
    from reconciliation_contract.bap_history import POLICY as BAP_POLICY, bap_key
    from .bap_history import insert_batch as insert_bap_batch
    bap_enabled = header.get("bap_history_policy") is not None
    if bap_enabled and (header["bap_history_policy"] != BAP_POLICY or header.get("schema_version") != 3):
        raise ValidationError("Politique d'historique BAP non prise en charge")
    from reconciliation_contract.departments import validate_departments
    from .models import CampaignDepartment
    from .matrix import validate_header as validate_matrix_header, store_matrix
    matrix_codes = validate_matrix_header(header)
    try:
        departments = validate_departments(header)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
    stream_hash = hashlib.sha256()
    stream_hash.update((json.dumps(header, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))

    progress = progress or (lambda *args, **kwargs: None)

    if header.get("schema_version") not in (2, 3):
        raise ValidationError("Version de campagne non prise en charge")
    v3 = header["schema_version"] == 3
    from reconciliation_contract import ODS_LABEL_POLICY
    ods_label_policy = header.get("ods_label_policy")
    if header.get("ods_party_policy") not in (None, ODS_PARTY_POLICY) or header.get("ods_party_policy") and not v3:
        raise ValidationError("Politique de tiers absents ODS/ODG non prise en charge")
    if ods_label_policy not in (None, ODS_LABEL_POLICY) or ods_label_policy and not v3:
        raise ValidationError("Politique de libellé ODS non prise en charge")
    piece_mode = header.get("piece_coherence_mode", "DIAGNOSTIC")
    if piece_mode not in ("DIAGNOSTIC", "ACTIVE"):
        raise ValidationError("Mode de cohérence SAGE inconnu")
    if piece_mode == "ACTIVE" and not v3:
        raise ValidationError("L'activation collective exige une campagne v3")
    if v3:
        from .multiple_import import validate_header

        validate_header(header)
    name, scope = header.get("name"), header.get("scope")
    if (
        not isinstance(name, str)
        or not name.strip()
        or len(name) > 200
        or not isinstance(scope, str)
        or not scope.strip()
        or len(scope) > 200
    ):
        raise ValidationError("Nom et périmètre de campagne requis (200 caractères maximum)")
    year = header.get("year")
    if year is not None and (type(year) is not int or not 2000 <= year <= 2200):
        raise ValidationError("Année de campagne invalide")
    active = Campaign.objects.select_for_update().filter(is_current=True).first()
    if active and active.scope != scope:
        raise ValidationError(
            "Périmètre différent : fournissez une extraction cumulative du même périmètre."
        )
    if active is None and not Campaign.objects.exists():
        active = archive_legacy(scope)
    previous = Campaign.objects.filter(scope=scope, fiscal_year=year).first()
    if previous is None and active and not active.inventory_complete:
        previous = active  # Reprise du travail antérieur, sans comparaison d'inventaires.
    campaign = prepared or Campaign.objects.create(
        name=name.strip(),
        scope=scope,
        fiscal_year=year,
        metadata=header,
        previous=previous,
        job=job,
        file_hash=job.file_hash if job else "",
    )
    if prepared:
        # Les décisions sont relues sous les verrous de publication, jamais figées
        # pendant le staging. Une autre campagne ne peut changer entre les deux.
        if campaign.previous_id is None and previous and not previous.inventory_complete:
            campaign.previous = previous
            campaign.save(update_fields=["previous"])
        elif campaign.previous_id != (previous.pk if previous else None):
            raise ValidationError("La campagne précédente a changé ; abandonnez cet import et recréez-le.")
    else:
        store_matrix(campaign, matrix_codes)
        CampaignDepartment.objects.bulk_create([
        CampaignDepartment(campaign=campaign, project_code=code, source=row["source"], consolidated=row["consolidated"],
                           pole=row.get("pole", "Hors DP"), pole_source=row.get("pole_source", ""))
            for code, row in departments.items()], batch_size=BATCH_SIZE)
    count, inventory_count, complete, proposals_started = 0, 0, False, False
    controls_started, control_count = False, 0
    batch, seen, group_keys = [], set(), set()
    control_batch = []
    odg_count, odg_started, odg_projects = 0, False, set()
    reviews_batch = []
    projects = {}
    inventory_projects_synchronized = False
    sage_batch, sage_count, sage_started = [], 0, False
    bap_batch, bap_targets, bap_count, bap_started = [], set(), 0, False
    if prepared:
        from imports_app.resumable import PersistentSet
        seen = PersistentSet(job, "publish_lines")
        group_keys = PersistentSet(job, "publish_groups")
        bap_targets = PersistentSet(job, "bap_targets", readonly=True)

        # Le parseur et toutes ses validations restent communs aux deux chemins.
        # Les photographies sources sont déjà durables : aucune réinsertion.
        insert_inventory = lambda *args: None
        insert_sage_batch = lambda *args: None
        insert_bap_batch = lambda *args: None
    else:
        insert_inventory = globals()["insert_inventory"]
    from .import_batches import publication_records
    for number, payload, proposal_batch in publication_records(stream, BATCH_SIZE):
        if complete:
            raise ValidationError("Données après la fin du fichier")
        if bap_batch and payload.get("type") != "bap_history":
            insert_bap_batch(campaign, bap_batch, bap_targets)
            bap_batch = []
        if not inventory_projects_synchronized and payload.get("type") != "inventory":
            if batch:
                insert_inventory(campaign, batch)
                batch = []
            projects = synchronize_inventory_projects(campaign, cache_limit=1000 if prepared else None)
            inventory_projects_synchronized = True
        if "complete" not in payload:
            stream_hash.update((json.dumps(payload, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
        if sage_batch and payload.get("type") != "sage_inventory":
            insert_sage_batch(campaign, sage_batch)
            sage_batch = []
        if "complete" in payload:
            if type(payload.get("odg_plan_count")) is not int or payload["odg_plan_count"] != odg_count:
                raise ValidationError("Compteur des plans ODG incohérent")
            if bap_enabled and (type(payload.get("bap_history_count")) is not int or payload["bap_history_count"] != bap_count):
                raise ValidationError("Compteur d'historique BAP incohérent")
            if sage_enabled and (
                type(payload.get("sage_inventory_count")) is not int
                or payload["sage_inventory_count"] != sage_count
                or payload.get("stream_sha256") != stream_hash.hexdigest()
            ):
                raise ValidationError("Inventaire Sage incomplet ou empreinte du flux incohérente")
            if sage_enabled:
                expected_sage = header.get("load_quality", {}).get("sage", {}).get("rows_final")
                if expected_sage is not None and expected_sage != sage_count:
                    raise ValidationError("Population Sage différente du compteur d'extraction")
            if control_batch:
                import_control_batch(campaign, control_batch)
                control_batch = []
            progress("Contrôles préparés", control_count)
            if v3 and any(
                type(payload.get(k)) is not int or payload[k] < 0
                for k in ("complete", "inventory_count", "control_count")
            ):
                raise ValidationError("Compteurs v3 entiers positifs requis")
            if batch:
                insert_inventory(campaign, batch)
                batch = []
            if payload["complete"] != count or payload.get("inventory_count") != inventory_count:
                raise ValidationError("Compteurs de campagne incohérents")
            if v3 and payload.get("control_count") != control_count:
                raise ValidationError("Compteur des contrôles incohérent")
            if v3:
                from django.db.models import Count

                actual = {
                    row["status"]: row["n"]
                    for row in campaign.controls.values("status").annotate(n=Count("pk"))
                }
                if payload.get("control_statuses") != actual:
                    raise ValidationError("Compteurs de diagnostics incohérents")
            complete = True
        elif payload.get("type") == "bap_history" and bap_enabled and not sage_started and not proposals_started and not odg_started:
            bap_started = True
            bap_batch.append(payload.get("data"))
            bap_count += 1
            if len(bap_batch) == BATCH_SIZE:
                insert_bap_batch(campaign, bap_batch, bap_targets)
                bap_batch = []
        elif payload.get("type") == "control" and v3:
            if batch:
                insert_inventory(campaign, batch)
                batch = []
            controls_started = proposals_started = True
            control_batch.append(payload.get("data"))
            control_count += 1
            if len(control_batch) == BATCH_SIZE:
                import_control_batch(campaign, control_batch)
                control_batch = []
                progress("Contrôles préparés", control_count)
        elif payload.get("type") == "odg_plan" and not proposals_started:
            from .odg_import import insert_plan
            data = payload.get("data")
            project = data.get("project_code") if isinstance(data, dict) else None
            if project in odg_projects:
                raise ValidationError("Plan ODG répété")
            insert_plan(campaign, data, prepared=prepared is not None)
            odg_projects.add(project)
            odg_count += 1
            odg_started = True
        elif payload.get("type") == "sage_inventory" and sage_enabled and not proposals_started and not odg_started:
            if batch:
                insert_inventory(campaign, batch)
                batch = []
            sage_started = True
            sage_batch.append(payload.get("data"))
            sage_count += 1
            if len(sage_batch) == BATCH_SIZE:
                insert_sage_batch(campaign, sage_batch)
                sage_batch = []
                progress("Inventaire Sage préparé", sage_count)
        elif payload.get("type") == "inventory" and not proposals_started and not sage_started and not bap_started and not odg_started:
            data = normalize_inventory(payload.get("atlas"), extended=v3, ods_label_policy=ods_label_policy)
            data = descriptive_inventory(payload, data, header)
            if year is not None and data["fiscal_year"] != year:
                raise ValidationError("L'inventaire contient une ligne hors de l'année de campagne")
            batch.append(data)
            if bap_enabled and (bap := bap_key(data.get("display_bap", ""))):
                bap_targets.add((data["project_code"], bap))
            inventory_count += 1
            if len(batch) == BATCH_SIZE:
                insert_inventory(campaign, batch)
                batch = []
                progress("Inventaire préparé", inventory_count)
        elif payload.get("type") == "proposal" and not controls_started:
            if payload.get("schema_version") != header["schema_version"]:
                raise ValidationError("Une proposition doit utiliser le schéma de sa campagne")
            if year is not None:
                from datetime import date

                for candidate in payload.get("evidence", []):
                    for row in candidate.get("rows", []):
                        try:
                            accounting_year = date.fromisoformat(
                                str(row.get("Date comptable"))[:10]
                            ).year
                        except ValueError as exc:
                            raise ValidationError(
                                "Date comptable SAGE invalide dans la campagne annuelle"
                            ) from exc
                        if accounting_year != year:
                            raise ValidationError("Preuve SAGE hors de l'année de campagne")
            if batch:
                insert_inventory(campaign, batch)
                batch = []
            proposals_started = True
            if payload.get("key") in group_keys:
                raise ValidationError("Groupe répété dans la campagne")
            group_keys.add(payload.get("key"))
            from reconciliation_contract.matching_policy import source_amounts, RESIDUAL_RULES
            try:
                precise_amounts = source_amounts(payload)
                if header.get("matching_tolerances") and precise_amounts is None:
                    raise ValueError("La politique de tolérance spécifique exige les montants Atlas exacts")
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            # Concordance inventaire / proposition, avant mutation de la projection de travail.
            parsed = [normalize_inventory(raw, extended=v3, ods_label_policy=ods_label_policy) for raw in payload.get("atlas", [])]
            with phase("publication_batch_reads"):
                first_in_batch = not proposal_batch.loaded
                proposal_batch.load(campaign, previous, normalize_inventory, inventory_key,
                                    extended=v3, ods_label_policy=ods_label_policy, projects=projects)
                if prepared and first_in_batch:
                    seen.prepare(proposal_batch.inventory)
                    group_keys.prepare(item.get("key") for item in proposal_batch.proposals)
            existing = proposal_batch.inventory
            for data in parsed:
                stored = existing.get(inventory_key(data))
                comparable = data
                if stored is not None and ("display_bap" not in stored or "display_bap" not in data):
                    stored = {k: v for k, v in stored.items() if k != "display_bap"}
                    comparable = {k: v for k, v in data.items() if k != "display_bap"}
                if stored != comparable or data["bap_status"] != "Envoyé SAGE":
                    raise ValidationError(
                        "Proposition absente de l'inventaire ou contradictoire avec celui-ci"
                    )
            group, lines = upsert_group(payload, number, seen, projects=projects, batch=proposal_batch)
            # Tous les membres participent au contexte : une modification chez un voisin
            # invalide aussi une ancienne allocation pourtant inchangée sur cette ligne.
            members = [source_snapshot(line)["atlas"] for line in lines]
            group.context_signature = digest(
                sorted(members, key=lambda item: json.dumps(item, sort_keys=True))
            )
            if payload["rule"] in RESIDUAL_RULES and header.get("matching_tolerances"):
                group.context_signature = digest([group.context_signature, precise_amounts, header["matching_tolerances"]])
            group.version += (
                1  # Une page ouverte avant l'import ne décide pas dans la nouvelle campagne.
            )
            group.save(update_fields=["context_signature", "version"])
            from .piece_coherence import validate_proposal_check

            diagnostic = validate_proposal_check(payload)
            frozen_group = CampaignGroup.objects.create(
                campaign=campaign, key=group.key,
                data={**group_snapshot(group), "auto_validation": payload.get("auto_validation"),
                      **({"matching_source_amounts": precise_amounts} if precise_amounts is not None else {}),
                      **({"piece_coherence": diagnostic} if diagnostic is not None else {})},
            )
            previous_reviews = proposal_batch.previous
            with phase("proposal_decision_carry"):
                for line in lines:
                    line.group = group
                    old = previous_reviews.get(line.pk)
                    if old and line.campaign_id != previous.pk:
                        # Le retour d'un exercice/périmètre toutes années reprend sa propre
                        # photographie, pas une décision faite dans un autre contexte.
                        from django.contrib.auth import get_user_model
                        from django.utils.dateparse import parse_datetime

                        prior = old.decision
                        line.validation_source = prior.get("validation_source", "MANUAL")
                        line.auto_validation_rule = prior.get("auto_validation_rule", "")
                        line.state = prior["state"]
                        line.values = prior["values"]
                        line.manual_assignment = prior.get("manual_assignment", [])
                        line.automatic_assignment = prior.get("automatic_assignment", {})
                        line.multiple_context = prior.get("multiple_context", {})
                        line.multiple_diagnostic = prior.get("multiple_diagnostic", {})
                        line.comment = prior["comment"]
                        line.source_signature = prior["source_signature"]
                        line.validated_at = parse_datetime(prior.get("validated_at") or "")
                        line.validation_origin_id = prior.get("origin_id")
                        author = get_user_model().objects.filter(pk=prior.get("actor_id")).first()
                        if author is None and "actor_id" not in prior:
                            author = (
                                get_user_model().objects.filter(username=prior.get("actor", "")).first()
                            )
                        line.updated_by = author
                    local_business = bool(line.inventory_link_id or line.adjustment_version
                                          or old and (old.decision.get("inventory_link") or old.decision.get("adjustment_version")))
                    line.inventory_link = None
                    line.adjustment_version = 0
                    line.campaign = campaign
                    fingerprint = signature(line)
                    unchanged = bool(old and old.fingerprint == fingerprint and not local_business)
                    comparison = "UNCHANGED" if unchanged else "CHANGED" if old else "NEW"
                    reasons = []
                    if local_business:
                        from .business import LOCAL_BUSINESS_REVIEW_REASON
                        line.source_signature = ""
                        reasons.append(LOCAL_BUSINESS_REVIEW_REASON)
                    if old and not unchanged:
                        current_source = source_record(line)
                        for field, label in {
                            **LABELS,
                            "atlas_label": "Libellé Atlas",
                            "sage_bap_number": "BAP SAGE",
                            "sage_third_party_code": "Code tiers SAGE",
                        }.items():
                            if old.source.get(field) != current_source.get(field):
                                reasons.append(
                                    f"{label} : {old.source.get(field) or '—'}"
                                    f" → {current_source.get(field) or '—'}"
                                )
                        if not reasons:
                            reasons.append(
                                "Proposition, preuves ou composition / montants du groupe modifiés"
                            )
                    if old and unchanged and old.decision.get("current") and line.state == "VALIDATED":
                        line.source_signature = fingerprint
                        comparison = "CARRIED"
                    elif line.version and not unchanged:
                        # Même un retour à une ancienne signature ne réactive pas une validation.
                        line.source_signature = ""
                    if not v3 and line.multiple_context:
                        line.source_signature = ""
                        comparison = "CHANGED"
                        reasons.append(
                            "Fichier historique sans contrôles : validation v3 non reportable"
                        )
                    line.save(
                        update_fields=[
                            "campaign",
                            "validation_source",
                            "auto_validation_rule",
                            "source_signature",
                            "state",
                            "values",
                            "manual_assignment",
                            "automatic_assignment",
                            "inventory_link",
                            "adjustment_version",
                            "multiple_context",
                            "multiple_diagnostic",
                            "comment",
                            "validated_at",
                            "validation_origin",
                            "updated_by",
                        ]
                    )
                    decision = decision_record(line)
                    if comparison == "CARRIED":
                        decision["actor"] = old.decision.get("actor", decision["actor"])
                    reviews_batch.append(CampaignReview(
                        campaign=campaign,
                        line=line,
                        group=frozen_group,
                        project=line.transaction.project,
                        source=source_record(line),
                        decision=decision,
                        comparison=comparison,
                        reasons=reasons,
                        fingerprint=fingerprint,
                    ))
                    if len(reviews_batch) >= BATCH_SIZE:
                        CampaignReview.objects.bulk_create(reviews_batch, batch_size=BATCH_SIZE)
                        reviews_batch.clear()
            count += 1
            if count % BATCH_SIZE == 0:
                progress("Propositions préparées", count)
        else:
            raise ValidationError("Ordre ou type d'enregistrement de campagne invalide")
    if prepared:
        seen.flush()
        group_keys.flush()
    if not complete:
        raise ValidationError("Campagne interrompue : marqueur de fin absent")
    if matrix_codes is not None:
        # A real Sage-only project must be selectable without inventing projects
        # from unused priority codes. Portfolios and existing labels stay intact.
        synchronize_inventory_projects(campaign, cache_limit=1000, sage=True)
    from .odg_import import validate_campaign_plans
    with phase("odg_plan_validation"):
        validate_campaign_plans(campaign, progress=progress)
    if year is not None and inventory_count == 0:
        raise ValidationError("La campagne annuelle ne contient aucune ligne Atlas")
    if header.get("department_policy"):
        actual = set(campaign.inventory.filter(present=True).values_list("project_code", flat=True).distinct())
        if actual != set(departments):
            raise ValidationError("Le périmètre des départements ne correspond pas aux projets du JDD Atlas")
    expected_reviews = campaign.inventory.filter(
        present=True, data__bap_status="Envoyé SAGE"
    ).count()
    if expected_reviews != len(seen):
        raise ValidationError("Des lignes Envoyé SAGE de l'inventaire n'ont pas de proposition")
    if reviews_batch:
        CampaignReview.objects.bulk_create(reviews_batch, batch_size=BATCH_SIZE)
    add_absences(campaign, progress=progress)
    progress("Comparaison des campagnes terminée", count)
    if v3:
        from .multiple_import import finalize_controls
        from .import_statistics import analyze_import_tables
        from .models import MultipleControl

        progress("Actualisation des statistiques des contrôles", control_count)
        with phase("control_statistics"):
            analyze_import_tables(
                (MultipleControl, control_count),
                (CampaignReview, expected_reviews),
            )
        with phase("validation_carry"):
            finalize_controls(campaign, progress=progress)
        progress("Report des validations contrôlé", count)
    if active:
        active.is_current = False
        active.save(update_fields=["is_current"])
    campaign.is_current = True
    campaign.published = True
    campaign.save(update_fields=["is_current", "published"])
    from .auto_validation import apply_automatic_validations

    progress("Validation automatique en cours", count)
    from .business import IMPORTING
    token = IMPORTING.set(True)
    try:
        with phase("automatic_collective_validations"):
            apply_automatic_validations(campaign, progress=progress)
    finally:
        IMPORTING.reset(token)
    if sage_enabled:
        # Le report intercampagne des affectations standard vérifie les capacités
        # dans les contrôles sources. Seules ces clés et les clés partagées sont
        # matérialisées ici ; les clés ODG dédiées attendent leur composition finale.
        from .global_control import initialize_controls
        with phase("source_controls"):
            initialize_controls(campaign, progress=progress, defer_odg=True)
        from .business_carry import carry_business_actions
        with phase("business_carry"):
            carry_business_actions(campaign, progress=progress)
        progress("Reprise des actions métier contrôlée", count)
        from .odg import apply_odg_cascade
        with phase("odg_cascade"):
            apply_odg_cascade(campaign, progress=progress)
        from .global_control import initialize_controls
        with phase("global_controls"):
            initialize_controls(campaign, progress=progress)
        from .import_statistics import analyze_import_tables
        from .models import CampaignGlobalControl
        with phase("global_control_statistics"):
            analyze_import_tables((CampaignGlobalControl, campaign.global_controls.count()))
    from .control_index import rebuild_campaign
    with phase("control_index"):
        rebuild_campaign(campaign, progress=progress)
    from .accounting import prepare_campaign
    from .sqlite_statistics import private_accounting_deferred, after_campaign_commit
    if not private_accounting_deferred.get():
        with phase("accounting"):
            prepare_campaign(campaign, progress=progress)
    after_campaign_commit(using=campaign._state.db or "default")
    from .history_sources import capture_campaign
    capture_campaign(campaign.pk)
    progress("Publication terminée", count)
    return count
