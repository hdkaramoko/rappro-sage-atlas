"""Présentation sans mutation de l'espace de décision et des montants proposés."""

from decimal import Decimal

from reconciliation_contract import STANDARD, control_identity, is_ods

from .business import retained_amount, source_amount
from .models import CampaignInventory


def workspace_context(line, siblings, collective, candidates, actions):
    inventories = (
        {
            row.business_key: row
            for row in CampaignInventory.objects.filter(
                campaign_id=line.campaign_id,
                business_key__in=[item.transaction.business_key for item in siblings],
                present=True,
            ).select_related("campaign", "adjustment")
        }
        if line.campaign_id
        else {}
    )
    amounts = {}
    for item in siblings:
        inventory = inventories.get(item.transaction.business_key)
        initial = source_amount(inventory) if inventory else item.transaction.total_project_charges
        current = retained_amount(inventory) if inventory else initial
        duplicate = bool(
            inventory
            and getattr(inventory, "adjustment", None)
            and inventory.adjustment.active
            and inventory.adjustment.reason == "DUPLICATE"
        )
        amounts[item.pk] = {
            "initial": initial,
            "current": current,
            "editable": bool(
                item.transaction.bap_status == "Envoyé SAGE"
                and inventory is not None
                and item.state != "VALIDATED"
                and not duplicate
                and not is_ods(inventory.data.get("sage_document_number", ""))
                and all(
                    control_identity(entry, sage=True)["strategy"] == STANDARD
                    for entry in candidates
                )
                and (not item.campaign_id or item.campaign.is_current and item.campaign.published)
            ),
        }
    for row in collective["rows"] if collective else []:
        row["display"] = amounts[row["line"].pk]

    def total(field):
        values = [value[field] for value in amounts.values()]
        return sum(values, Decimal(0)) if all(value is not None for value in values) else None

    initial_total, current_total = total("initial"), total("current")
    validated = sum(item.state == "VALIDATED" and not item.stale for item in siblings)
    available_refs = {entry["ref"] for entry in collective["entries"]} if collective else set()
    return {
        "individual": amounts.get(line.pk, {}),
        "initial_total": initial_total,
        "current_total": current_total,
        "gap": line.group.sage_total - current_total
        if current_total is not None and line.group.sage_total is not None
        else None,
        "count": len(siblings),
        "validated": validated,
        "pending": len(siblings) - validated,
        "sage_count": len(candidates),
        "entries": [{**entry, "available": entry["ref"] in available_refs} for entry in candidates],
        "default_mode": "group"
        if collective and not actions.get("individual_error")
        else "individual",
    }
