"""Projection bornée des dépendances de reprise ; aucun nouveau moteur de décision."""

import copy
import hashlib
from collections import defaultdict
from itertools import islice

from django.db import models, transaction
from django.db.models import Count, Max, Q
from reconciliation_contract import digest

from .history import plain, store_evidence_batch
from .history_content import (
    InvalidHistory,
    fetch_proofs,
    inventory_content,
    inventory_row,
    logical_payload,
    projection_keys,
    resolved_batches,
    sage_content,
    sage_row,
    valid_header,
)


def pack(row):
    return plain(
        {field.attname: getattr(row, field.attname) for field in row._meta.concrete_fields
         if not (row._meta.model_name == "campaigninventory" and field.name == "jdd_source")}
    )


def restore(model, values):
    values = copy.deepcopy(values)
    fields = {f.attname: f for f in model._meta.concrete_fields}
    result = model(
        **{
            name: fields[name].to_python(value)
            if not isinstance(fields[name], models.JSONField)
            else value
            for name, value in values.items()
        }
    )
    result._state.adding = False
    return result


def valid_projection(record):
    return valid_header(record)


@transaction.atomic
def capture_campaign(campaign_id, keys=None):
    from .models import (
        Campaign,
        CampaignAction,
        CampaignInventory,
        CampaignReview,
        CampaignSageEntry,
        ControlContribution,
        HistoryCoverage,
        HistorySource,
        ManualAllocation,
        ReviewEvent,
    )

    campaign = Campaign.all_objects.get(pk=campaign_id)
    reviews = CampaignReview.objects.filter(campaign=campaign, decision__state="VALIDATED")
    pending = CampaignAction.objects.filter(inventory__campaign=campaign, kind="CARRY_PENDING")
    # Les témoins font partie des dépendances de retour, même sans action propre.
    witness_keys = set()
    from .history_duplicates import capture_duplicate

    for duplicate in campaign.inventory.filter(adjustment__reason="DUPLICATE").iterator(
        chunk_size=250
    ):
        witness_keys.update(w["business_key"] for w in capture_duplicate(duplicate)["witnesses"])
    relevant = (
        Q(business_version__gt=0)
        | Q(adjustment__active=True)
        | Q(inventory_match__active=True)
        | Q(business_key__in=reviews.values("line__transaction__business_key"))
        | Q(pk__in=pending.values("inventory_id"))
    )
    inherited = HistorySource.objects.filter(campaign_id=campaign.previous_id).values(
        "business_key"
    )
    existing = HistorySource.objects.filter(campaign=campaign).values("inventory_id")
    query = CampaignInventory.objects.filter(campaign=campaign).filter(
        Q(present=True) & relevant
        | Q(business_key__in=inherited)
        | Q(pk__in=existing)
        | Q(business_key__in=witness_keys)
    )
    if keys is not None:
        query = query.filter(business_key__in=set(keys) | witness_keys)
    stream = (
        query.select_related("adjustment", "inventory_match")
        .order_by("pk")
        .iterator(chunk_size=500)
    )
    coverage, _ = HistoryCoverage.objects.get_or_create(campaign=campaign)
    counts = dict(coverage.source_counts)
    complete = True
    observation_hash, observation_count = hashlib.sha256(), 0
    while batch := list(islice(stream, 500)):
        business_keys = [row.business_key for row in batch]
        action_ids = {
            row["inventory_id"]: row["latest"]
            for row in CampaignAction.objects.filter(inventory_id__in=[r.pk for r in batch])
            .values("inventory_id")
            .annotate(latest=Max("pk"))
        }
        pending_ids = set(
            CampaignAction.objects.filter(
                inventory_id__in=[r.pk for r in batch], kind="CARRY_PENDING"
            ).values_list("inventory_id", flat=True)
        )
        review_ids = {
            row["line__transaction__business_key"]: row["latest"]
            for row in ReviewEvent.objects.filter(
                campaign=campaign, line__transaction__business_key__in=business_keys
            )
            .values("line__transaction__business_key")
            .annotate(latest=Max("pk"))
        }
        counts.update(
            {
                r["source_id"]: r["n"]
                for r in campaign.inventory.filter(
                    present=True, source_id__in=[row.source_id for row in batch]
                )
                .values("source_id")
                .annotate(n=Count("pk"))
            }
        )
        allocations = defaultdict(list)
        links = [row.inventory_match.pk for row in batch if getattr(row, "inventory_match", None)]
        for allocation in ManualAllocation.objects.filter(link_id__in=links).order_by("pk"):
            allocations[allocation.link_id].append(pack(allocation))
        refs = set(
            ManualAllocation.objects.filter(link_id__in=links).values_list(
                "entry__entry_ref", flat=True
            )
        )
        contribution_refs = defaultdict(set)
        for key, contributions in ControlContribution.objects.filter(
            control__campaign=campaign, line__transaction__business_key__in=business_keys
        ).values_list("line__transaction__business_key", "entries"):
            refs.update(contributions)
            contribution_refs[key].update(contributions)
        sage, entry_refs = {}, {}
        selected_entries = (
            CampaignSageEntry.objects.filter(campaign=campaign)
            .filter(
                Q(entry_ref__in=refs)
                | Q(pk__in=[a["entry_id"] for values in allocations.values() for a in values])
            )
            .iterator(chunk_size=500)
        )
        while entries := list(islice(selected_entries, 500)):
            payloads = {entry.pk: sage_content(pack(entry)) for entry in entries}
            store_evidence_batch(payloads.values())
            for entry in entries:
                sage[str(entry.pk)] = digest(payloads[entry.pk])
                entry_refs[entry.pk] = entry.entry_ref
        records = []
        atlas_contents = {row.pk: inventory_content(pack(row)) for row in batch}
        store_evidence_batch(atlas_contents.values())
        for row in batch:
            from .historical_observations import observation_digest
            observation_hash.update(bytes.fromhex(observation_digest(pack(row))))
            observation_count += 1
            adjustment, link = (
                getattr(row, "adjustment", None),
                getattr(row, "inventory_match", None),
            )
            duplicate_key = None
            if adjustment and adjustment.reason == "DUPLICATE":
                from .history_duplicates import capture_duplicate

                duplicate_payload = capture_duplicate(row)
                duplicate_key = store_evidence_batch([duplicate_payload])[0]
            supported = True
            complete &= supported
            needed = (
                contribution_refs[row.business_key]
                | {
                    entry_refs[a["entry_id"]]
                    for a in allocations[link.pk]
                    if a["entry_id"] in entry_refs
                }
                if link
                else contribution_refs[row.business_key]
            )
            records.append(
                HistorySource(
                    inventory=row,
                    campaign=campaign,
                    business_key=row.business_key,
                    project_code=row.project_code,
                    source_id=row.source_id,
                    payload={
                        "version": 2,
                        "complete": supported,
                        "inventory": {
                            **{k: v for k, v in pack(row).items() if k != "data"},
                            "data_ref": digest(atlas_contents[row.pk]),
                        },
                        "adjustment": pack(adjustment) if adjustment else None,
                        "link": pack(link) if link else None,
                        "allocations": allocations[link.pk] if link else [],
                        "sage": {
                            pk: proof for pk, proof in sage.items() if entry_refs[int(pk)] in needed
                        },
                        "source_count": counts.get(row.source_id, 0),
                        "carry_pending": row.pk in pending_ids,
                        **({"duplicate_evidence": duplicate_key} if duplicate_key else {}),
                        "events": (
                            [{"kind": "action", "id": action_ids[row.pk]}]
                            if row.pk in action_ids
                            else []
                        )
                        + (
                            [{"kind": "review", "id": review_ids[row.business_key]}]
                            if row.business_key in review_ids
                            else []
                        ),
                        "unavailable": []
                        if supported
                        else ["Témoins de doublon : ancien inventaire encore requis"],
                    },
                )
            )
        for record in records:
            record.payload["sha256"] = digest(record.payload)
        HistorySource.objects.bulk_create(
            records,
            update_conflicts=True,
            unique_fields=["inventory"],
            update_fields=["payload", "campaign", "business_key", "project_code", "source_id"],
            batch_size=500,
        )
    coverage.source_counts = counts
    if keys is None:
        coverage.complete = complete
        coverage.inventory_count = campaign.inventory.count()
        if (
            campaign.inventory_complete and complete
            and observation_count == coverage.inventory_count
            and HistorySource.objects.filter(campaign=campaign).count() == observation_count
        ):
            from .historical_observations import finish_manifest

            coverage.observation_manifest = finish_manifest(
                campaign.pk, observation_count, observation_hash
            )
        else:
            coverage.observation_manifest = {}
    elif not complete:
        coverage.complete = False
    if keys is not None:
        coverage.inventory_count = campaign.inventory.count()
        known = HistorySource.objects.filter(campaign=campaign)
        if not coverage.complete and known.count() == coverage.inventory_count:
            coverage.complete = all(
                valid_projection(record) for record in known.iterator(chunk_size=500)
            )
    coverage.save()
    if keys is None:
        from .history import _batch

        if _batch.get() is not None:
            _batch.get()["campaigns"].pop(campaign_id, None)


def source_rows(campaign, keys=None):
    """None impose le repli exact ; [] signifie couverture complète sans décision."""
    from django.contrib.auth import get_user_model

    from .models import (
        AtlasAdjustment,
        CampaignInventory,
        CampaignSageEntry,
        HistoryCoverage,
        HistorySource,
        ManualAllocation,
        ManualReconciliation,
    )

    coverage = HistoryCoverage.objects.filter(campaign=campaign, complete=True).first()
    if not coverage:
        return None
    query = HistorySource.objects.filter(campaign=campaign)
    if keys is not None:
        query = query.filter(business_key__in=keys)
    records = list(query.order_by("inventory_id"))
    if any(not valid_projection(record) for record in records):
        return None
    proof_keys = {key for record in records for key in projection_keys(record.payload)} - {None, ""}
    proofs = fetch_proofs(proof_keys)
    if set(proofs) != proof_keys:
        return None
    actor_ids = {
        record.payload[k]["actor_id"]
        for record in records
        for k in ("adjustment", "link")
        if record.payload[k] and record.payload[k]["actor_id"]
    }
    actors = get_user_model().objects.in_bulk(actor_ids)
    result = []
    entries = {}
    for record in records:
        try:
            value = logical_payload(record, proofs)
        except (InvalidHistory, KeyError, TypeError, ValueError):
            return None
        row = restore(CampaignInventory, value["inventory"])
        row.campaign = campaign
        for pk, key in value["sage"].items():
            occurrence = (int(pk), key)
            if occurrence not in entries:
                entries[occurrence] = restore(
                    CampaignSageEntry, sage_row(proofs[key], int(pk), campaign.pk)
                )
        row._history_sage = {int(pk): entries[int(pk), key] for pk, key in value["sage"].items()}
        row._history_allocations = []
        row._history_source_count = value["source_count"]
        row._history_pending = value.get("carry_pending", False)
        adjustment = value.get("adjustment")
        if adjustment and adjustment.get("reason") == "DUPLICATE":
            from .history_duplicates import valid_duplicate

            duplicate = proofs.get(value.get("duplicate_evidence"))
            if duplicate is None or not valid_duplicate(duplicate, row):
                return None
            row._history_duplicate_witnesses = [w["business_key"] for w in duplicate["witnesses"]]
        for field, model in (
            ("adjustment", AtlasAdjustment),
            ("inventory_match", ManualReconciliation),
        ):
            data = value["link" if field == "inventory_match" else field]
            obj = restore(model, data) if data else None
            if obj:
                obj._state.fields_cache["actor"] = actors.get(obj.actor_id)
                obj._state.fields_cache["inventory"] = row
            row._state.fields_cache[field] = obj
        for data in value["allocations"]:
            if data["entry_id"] not in row._history_sage:
                return None
            allocation = restore(ManualAllocation, data)
            allocation._state.fields_cache["entry"] = row._history_sage[data["entry_id"]]
            row._history_allocations.append(allocation)
        if getattr(row, "inventory_match", None):
            row.inventory_match._history_allocations = row._history_allocations
        result.append(row)
    return result


def previous_observations(campaign, keys):
    from .models import CampaignInventory, HistorySource

    found = {}
    query = HistorySource.objects.filter(campaign=campaign, business_key__in=keys)
    for records, proofs in resolved_batches(query):
        for record in records:
            try:
                found[record.business_key] = restore(
                    CampaignInventory, inventory_row(record, proofs)
                )
            except (InvalidHistory, KeyError, TypeError, ValueError):
                continue
    missing = set(keys) - set(found)
    if missing:
        found.update(
            {
                r.business_key: r
                for r in CampaignInventory.objects.filter(
                    campaign=campaign, business_key__in=missing
                ).only("business_key", "data", "present")
            }
        )
    return found


def old_sage(campaigns, references=None):
    """Retourne les preuves pertinentes avec leur multiplicité, sans ancien SAGE."""
    result = {}
    for campaign in campaigns:
        rows = source_rows(campaign)
        if rows is None:
            return None
        for row in rows:
            for pk, entry in row._history_sage.items():
                if references is None or entry.entry_ref in references:
                    result[pk] = entry
    return list(result.values())
