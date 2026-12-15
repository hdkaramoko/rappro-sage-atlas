"""Contexte figé de lecture ; les droits et capacités restent des faits courants."""

import copy
import json
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, time
from functools import wraps

from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, models, transaction
from django.utils.dateparse import parse_datetime
from reconciliation_contract import digest

_batch = ContextVar("historical_context_batch", default=None)
POLICIES = (
    "schema_version",
    "amount_field",
    "tolerance",
    "sage_exclusions",
    "validation_policy",
    "matching_tolerances",
    "sage_amount_currency",
    "odg_policy",
    "ods_party_policy",
)
ATLAS_FIELDS = (
    "project_code",
    "fiscal_year",
    "source_id",
    "display_bap",
    "sage_bap_number",
    "bap_status",
    "sage_document_number",
    "accounting_date",
    "sage_third_party_code",
    "atlas_label",
    "sage_label",
    "total_sage_charges",
    "total_project_charges",
    "currency",
)


class ExactHistoryEncoder(DjangoJSONEncoder):
    def default(self, value):
        if isinstance(value, (datetime, date, time)):
            return value.isoformat()
        return super().default(value)


def plain(value):
    return json.loads(json.dumps(value, cls=ExactHistoryEncoder, ensure_ascii=False))


def same_payload(left, right):
    # L'égalité Python confond True et 1, ou 1 et 1.0 ; le contenu JSON exact non.
    return json.dumps(left, sort_keys=True, ensure_ascii=False, allow_nan=False) == json.dumps(
        right, sort_keys=True, ensure_ascii=False, allow_nan=False
    )


def event_body(event):
    if hasattr(event, "snapshot"):
        body = copy.deepcopy(event.snapshot)
        body.pop("collective_request", None)  # Identifiant de transport ajouté par le collectif.
        return body
    if hasattr(event, "before"):
        return {"kind": event.kind, "before": event.before, "after": event.after}
    return {"action": event.action, "data": event.data}


def valid_context(event, body=None):
    context = event.historical_context
    if not context or context.get("version") != 1:
        return False
    payload = {k: v for k, v in context.items() if k != "sha256"}
    identity = context.get("identity", {})
    try:
        at = parse_datetime(identity.get("at", ""))
    except (ValueError, TypeError):
        return False
    return (
        identity.get("type") == event._meta.label
        and identity.get("id") == event.pk
        and at == event.created_at
        and digest(payload) == context.get("sha256")
        and context.get("event_sha256")
        == digest(plain(event_body(event) if body is None else body))
    )


def evidence(payload, using="default"):
    from .models import HistoryEvidence

    payload = plain(payload)
    key = digest(payload)
    cache = _batch.get()
    if cache is not None and key in cache["proofs"]:
        return key
    if cache is not None:
        cache["pending_proofs"][key] = payload
        cache["proofs"].add(key)
        return key
    stored, _ = HistoryEvidence.objects.using(using).get_or_create(
        key=key, defaults={"payload": payload}
    )
    if not same_payload(stored.payload, payload):
        raise ValidationError("Conflit de contenu sur une preuve historique.")
    if cache is not None:
        if len(cache["proofs"]) >= 500:
            cache["proofs"].clear()
        cache["proofs"].add(key)
    return key


def store_evidence_batch(payloads, using="default"):
    """Une lecture et une insertion par lot, avec vérification des conflits."""
    from .models import HistoryEvidence

    values = {digest(plain(payload)): plain(payload) for payload in payloads}
    for attempt in range(3):
        existing = HistoryEvidence.objects.using(using).in_bulk(values)
        if any(not same_payload(existing[key].payload, values[key]) for key in existing):
            raise ValidationError("Conflit de preuve historique.")
        additions = [
            HistoryEvidence(key=key, payload=value)
            for key, value in values.items()
            if key not in existing
        ]
        if not additions:
            break
        try:
            with transaction.atomic(using=using):
                HistoryEvidence.objects.using(using).bulk_create(additions, batch_size=500)
            break
        except IntegrityError:
            if attempt == 2:
                raise
    if _batch.get() is not None:
        if len(_batch.get()["proofs"]) + len(values) > 1000:
            _batch.get()["proofs"].clear()
        _batch.get()["proofs"].update(values)
    return list(values)


def flush_pending(using="default"):
    batch = _batch.get()
    if batch is None:
        return
    pending = batch["pending_proofs"]
    if pending:
        store_evidence_batch(list(pending.values()), using)
        pending.clear()
    for model, records in tuple(batch["events"].items()):
        if not records:
            continue
        persisted = model.objects.using(using).in_bulk(records)
        for pk, event in records.items():
            if not valid_context(event, event_body(persisted[pk])):
                raise ValidationError("Conflit de contenu avant finalisation du contexte.")
        models.QuerySet(model=model, using=using).bulk_update(
            list(records.values()), ["historical_context"], batch_size=500
        )
        records.clear()


@contextmanager
def historical_batch(*, isolated=False):
    # Un savepoint dont l'échec est rattrapé ne doit ni vider la file du parent,
    # ni lui transmettre des événements ou preuves annulés.
    parent = _batch.get()
    if parent is not None and not isolated:
        yield
        return
    token = _batch.set(
        {
            "proofs": set(),
            "campaigns": defaultdict(set),
            "pending_proofs": {},
            "events": defaultdict(dict),
        }
    )
    try:
        yield
        flush_pending()
        if parent is not None:
            for campaign_id, keys in _batch.get()["campaigns"].items():
                parent["campaigns"][campaign_id].update(keys)
            return
        from .history_sources import capture_campaign

        for campaign_id, keys in tuple(_batch.get()["campaigns"].items()):
            capture_campaign(campaign_id, keys=keys)
    finally:
        _batch.reset(token)


def history_batch(function):
    @wraps(function)
    def run(*args, **kwargs):
        with historical_batch():
            return function(*args, **kwargs)

    return run


def attach_contexts(events, *, using="default"):
    """Appelé après attribution des PK, dans la transaction de l'insert."""
    if not events:
        return
    from .history_sources import capture_campaign

    campaigns = defaultdict(set)
    salary_proofs = {}
    if events[0]._meta.model_name == "salaryevent":
        from .history_sources import pack
        from .models import CampaignSageEntry, SalaryContribution

        saga = defaultdict(list)
        contributions = defaultdict(list)
        for row in CampaignSageEntry.objects.filter(
            campaign_id__in={e.campaign_id for e in events},
            entry_ref__in={e.line.entry_ref for e in events},
        ).iterator(chunk_size=500):
            saga[row.campaign_id, row.entry_ref].append(pack(row))
        for row in SalaryContribution.objects.filter(
            campaign_id__in={e.campaign_id for e in events}, line_id__in={e.line_id for e in events}
        ).iterator(chunk_size=500):
            contributions[row.campaign_id, row.line_id].append(pack(row))
        for event in events:
            salary_proofs[event.pk] = {
                "origin": event.line.source,
                "sage": saga[event.campaign_id, event.line.entry_ref],
                "contributions_before_refresh": contributions[event.campaign_id, event.line_id],
            }
        store_evidence_batch(salary_proofs.values(), using)
    for event in events:
        if event.historical_context:
            raise ValidationError("Un événement nouveau ne peut importer une preuve préfabriquée.")
        campaign = event.campaign if hasattr(event, "campaign") else event.inventory.campaign
        actor = event.actor
        source, proof = {}, None
        provenance = None
        duplicate_key = None
        if hasattr(event, "inventory"):
            inventory = event.inventory
            source = {k: inventory.data.get(k) for k in ATLAS_FIELDS}
            source.update(
                project_code=inventory.project_code,
                fiscal_year=inventory.fiscal_year,
                source_id=inventory.source_id,
                business_key=inventory.business_key,
            )
            from django.db.models import Q

            from .history_sources import pack
            from .models import (
                CampaignSageEntry,
                ControlContribution,
                HistorySource,
            )

            body = event_body(event)
            from .history_duplicates import capture_duplicate, concerns_duplicate

            if concerns_duplicate(body):
                duplicate_key = evidence(capture_duplicate(inventory), using)
            parts = [
                part
                for state in ("before", "after")
                for part in (body.get(state, {}).get("link") or {}).get("allocations", [])
            ]
            references = {p.get("ref") for p in parts} - {None}
            for refs in ControlContribution.objects.filter(
                control__campaign=campaign, line__transaction__business_key=inventory.business_key
            ).values_list("entries", flat=True):
                references.update(refs)
            record_ids = {p.get("record_id") for p in parts} - {None}
            rows = (
                list(
                    CampaignSageEntry.objects.filter(campaign=campaign)
                    .filter(Q(entry_ref__in=references) | Q(record_id__in=record_ids))
                    .order_by("pk")
                )
                if parts or references
                else []
            )
            sage = [pack(row) for row in rows]
            origin = body.get("after", {}).get("origin_inventory")
            if origin:
                prior = HistorySource.objects.filter(inventory_id=origin).first()
                if prior:
                    provenance = {
                        "inventory_id": origin,
                        "campaign_id": body.get("after", {}).get("origin_campaign"),
                        "events": prior.payload.get("events", []),
                    }
                    from .history_content import fetch_proofs, sage_row

                    proofs = fetch_proofs(prior.payload.get("sage", {}).values())
                    for pk, proof_key in prior.payload.get("sage", {}).items():
                        if proof_key not in proofs:
                            continue
                        row = sage_row(proofs[proof_key], int(pk), prior.campaign_id)
                        if (
                            row
                            and row not in sage
                            and (row["entry_ref"] in references or row["record_id"] in record_ids)
                        ):
                            sage.append(row)
            if sage:
                proof = evidence({"sage": sage}, using)
        elif hasattr(event, "snapshot"):
            line = event.line
            source = {
                k: copy.deepcopy(v)
                for k, v in event.snapshot.get("source", {}).get("atlas", {}).items()
                if k in ATLAS_FIELDS
            }
            for key in ATLAS_FIELDS:
                if hasattr(line.transaction, key):
                    source[key] = getattr(line.transaction, key)
            if not source:
                source = {k: getattr(line.transaction, k, None) for k in ATLAS_FIELDS}
            source.update(
                project_code=line.transaction.project.code,
                business_key=line.transaction.business_key,
            )
            proof = evidence(
                {
                    "group": line.group.evidence,
                    "rule": line.group.rule,
                    "context_signature": line.group.context_signature,
                },
                using,
            )
        else:
            line = event.line
            source = {
                "project_code": line.project_code,
                "fiscal_year": line.fiscal_year,
                "entry_ref": line.entry_ref,
                "amount": str(line.amount),
                "version": line.version,
                "origin_campaign_id": line.origin_campaign_id,
            }
            proof = evidence(salary_proofs[event.pk], using)
        project = source.get("project_code")
        department = None
        if campaign and project:
            from .models import CampaignDepartment

            cache = _batch.get()
            departments = cache.setdefault("departments", {}) if cache is not None else {}
            pair = (campaign.pk, project)
            if pair not in departments:
                departments[pair] = (
                    CampaignDepartment.objects.filter(campaign=campaign, project_code=project)
                    .values("source", "consolidated", "pole")
                    .first()
                )
            department = departments[pair]
        missing_sage = hasattr(event, "inventory") and bool(parts or references) and not proof
        payload = plain(
            {
                "version": 1,
                "complete": bool(campaign and project and not missing_sage),
                "event_sha256": digest(plain(event_body(event))),
                "identity": {"type": event._meta.label, "id": event.pk, "at": event.created_at},
                "campaign": {
                    "id": campaign.pk,
                    "name": campaign.name,
                    "scope": campaign.scope,
                    "date": campaign.created_at,
                    "previous_id": campaign.previous_id,
                }
                if campaign
                else None,
                "actor": {"id": event.actor_id, "label": str(actor) if actor else "Automatique"},
                "source": source,
                "evidence": proof,
                **({"duplicate_evidence": duplicate_key} if duplicate_key else {}),
                "department": department,
                "origin": provenance,
                "policies": {k: campaign.metadata.get(k) for k in POLICIES} if campaign else {},
                "unavailable": (["Preuve SAGE historique indisponible"] if missing_sage else [])
                + ([] if campaign else ["Campagne d’origine non documentée"]),
            }
        )
        event.historical_context = {**payload, "sha256": digest(payload)}
        if campaign and source.get("business_key"):
            campaigns[campaign.pk].add(source["business_key"])
        batch = _batch.get()
        if batch is not None:
            batch["events"][type(event)][event.pk] = event
            if sum(len(records) for records in batch["events"].values()) >= 500:
                flush_pending(using)
    # QuerySet de base réservé à l'attachement initial : aucune API de réécriture.
    if _batch.get() is None:
        models.QuerySet(model=type(events[0]), using=using).bulk_update(
            events, ["historical_context"], batch_size=500
        )
    batch = _batch.get()
    if batch is not None:
        for campaign_id, keys in campaigns.items():
            batch["campaigns"][campaign_id].update(keys)
    else:
        for campaign_id, keys in campaigns.items():
            capture_campaign(campaign_id, keys=keys)


def read_context(event, proofs=None):
    """Aucun inventaire requis. Une lacune ancienne reste explicitement inconnue."""
    if valid_context(event):
        context = copy.deepcopy(event.historical_context)
        key = context.get("evidence")
        if key:
            from .models import HistoryEvidence

            proof = (
                proofs.get(key)
                if proofs is not None
                else HistoryEvidence.objects.filter(pk=key).first()
            )
            if proof is None or digest(proof.payload) != key:
                context["complete"] = False
                context["unavailable"] = ["Preuve mutualisée absente ou incohérente"]
            else:
                context["evidence_payload"] = copy.deepcopy(proof.payload)
        duplicate_key = context.get("duplicate_evidence")
        from .history_duplicates import concerns_duplicate, valid_event_duplicate

        if hasattr(event, "after") and concerns_duplicate(event_body(event)) and not duplicate_key:
            context["complete"] = False
            context.setdefault("unavailable", []).append("Témoins historiques non documentés")
        if duplicate_key:
            from .models import HistoryEvidence

            proof = (
                proofs.get(duplicate_key)
                if proofs is not None
                else HistoryEvidence.objects.filter(pk=duplicate_key).first()
            )
            if (
                proof is None
                or digest(proof.payload) != duplicate_key
                or not valid_event_duplicate(proof.payload, context)
            ):
                context["complete"] = False
                context.setdefault("unavailable", []).append(
                    "Preuve de doublon absente ou incohérente"
                )
            else:
                context["duplicate_payload"] = copy.deepcopy(proof.payload)
        return context
    return {
        "version": 0,
        "complete": False,
        "actor": {
            "id": event.actor_id,
            "label": f"Auteur #{event.actor_id} (attribution historique indisponible)"
            if event.actor_id
            else "Auteur inconnu",
        },
        "unavailable": ["Contexte ancien absent ou incohérent ; source historique exacte requise"],
    }


def decorate_events(events):
    from .models import HistoryEvidence

    keys = {
        event.historical_context.get(field)
        for event in events
        if event.historical_context
        for field in ("evidence", "duplicate_evidence")
    }
    proofs = HistoryEvidence.objects.in_bulk(keys - {None})
    for event in events:
        event.history_context = read_context(event, proofs)
        event.actor_label = event.history_context["actor"]["label"]
    return events
