"""Preuve des témoins, selon la définition métier existante du doublon."""

from .history import plain


def content(data):
    return {k: v for k, v in data.items() if k not in ("source_id", "display_bap")}


def capture_duplicate(inventory):
    expected = content(inventory.data)
    witnesses = []
    rows = (
        inventory.campaign.inventory.filter(
            project_code=inventory.project_code, fiscal_year=inventory.fiscal_year, present=True
        )
        .exclude(pk=inventory.pk)
        .only("pk", "business_key", "source_id", "data")
    )
    for row in rows.iterator(chunk_size=250):
        if content(row.data) == expected:
            witnesses.append(
                {
                    "inventory_id": row.pk,
                    "business_key": row.business_key,
                    "source_id": row.source_id,
                }
            )
    return plain(
        {
            "version": 1,
            "campaign_id": inventory.campaign_id,
            "business_key": inventory.business_key,
            "project_code": inventory.project_code,
            "fiscal_year": inventory.fiscal_year,
            "content": expected,
            "witnesses": sorted(witnesses, key=lambda row: row["business_key"]),
        }
    )


def valid_duplicate(payload, inventory):
    if not isinstance(payload, dict) or payload.get("version") != 1:
        return False
    witnesses = payload.get("witnesses")
    return (
        payload.get("campaign_id") == inventory.campaign_id
        and payload.get("business_key") == inventory.business_key
        and payload.get("project_code") == inventory.project_code
        and payload.get("fiscal_year") == inventory.fiscal_year
        and payload.get("content") == content(inventory.data)
        and isinstance(witnesses, list)
        and all(
            isinstance(row, dict)
            and row.get("business_key")
            and row.get("source_id")
            and row.get("inventory_id")
            for row in witnesses
        )
        and len({row["business_key"] for row in witnesses}) == len(witnesses)
        and inventory.business_key not in {row["business_key"] for row in witnesses}
    )


def concerns_duplicate(body):
    return any(
        (body.get(state, {}).get("adjustment") or {}).get("reason") == "DUPLICATE"
        for state in ("before", "after")
    )


def valid_event_duplicate(proof, context):
    if not isinstance(proof, dict) or proof.get("version") != 1:
        return False
    source = context.get("source") or {}
    expected = (context.get("campaign") or {}).get("id")
    return (
        proof.get("campaign_id") == expected
        and all(
            proof.get(key) == source.get(key)
            for key in ("business_key", "project_code", "fiscal_year")
        )
        and isinstance(proof.get("witnesses"), list)
        and all(
            isinstance(row, dict)
            and row.get("business_key")
            and row.get("source_id")
            and row.get("inventory_id")
            for row in proof["witnesses"]
        )
        and len({row["business_key"] for row in proof["witnesses"]}) == len(proof["witnesses"])
        and all(
            proof.get("content", {}).get(key) == value
            for key, value in source.items()
            if key not in ("business_key", "source_id", "display_bap")
        )
    )
