"""One decision for explicitly zeroed incomplete sources, without a reconciliation."""

from collections import defaultdict

from django.db.models import Q
from reconciliation_contract import entry_from_sage
from reconciliation_contract.sage_inventory import CAPABILITY

from .incomplete_accounting import missing_mask
from .models import CampaignGroup, CampaignReview

POLICY_VERSION = 1
SAGE_APPEARED = "Une correspondance Sage est apparue : correction à zéro à revoir."


def explicit_zero(inventory):
    adjustment = getattr(inventory, "adjustment", None)
    return bool(
        inventory.present
        and missing_mask(inventory.data, inventory.fiscal_year)
        and adjustment
        and adjustment.active
        and adjustment.reason == "AMOUNT"
        and adjustment.amount == 0
        and adjustment.comment.strip()
    )


def sage_correspondence_ids(inventories, campaign):
    """Use existing control keys and frozen engine candidates, with batch reads.

    An ambiguous proposal also requires review. No ranking or new search rule
    is introduced, and a reservation does not make an existing match disappear.
    """
    inventories = list(inventories)
    if not inventories:
        return set()
    by_key = {row.business_key: row.pk for row in inventories}
    keys = set(
        campaign.sage_inventory.filter(
            eligible=True,
            data__entry__identity_complete=True,
            control_key__in={row.control_key for row in inventories},
        ).values_list("control_key", flat=True)
    )
    result = {row.pk for row in inventories if row.control_key in keys}
    reviews = list(
        CampaignReview.objects.filter(
            campaign=campaign,
            line__transaction__business_key__in=by_key,
        ).values_list("line__transaction__business_key", "group_id")
    )
    references = defaultdict(set)
    for group in CampaignGroup.objects.filter(pk__in={gid for _, gid in reviews}):
        for candidate in group.data.get("evidence", []):
            for raw in candidate.get("rows", []):
                entry = entry_from_sage(raw)
                if entry.get("identity_complete") and raw.get("entry_ref") == entry["ref"]:
                    references[group.pk].add(entry["ref"])
    all_refs = {ref for refs in references.values() for ref in refs}
    eligible = (
        set(
            campaign.sage_inventory.filter(
                eligible=True,
                entry_ref__in=all_refs,
                data__entry__identity_complete=True,
            ).values_list("entry_ref", flat=True)
        )
        if all_refs
        else set()
    )
    for key, group_id in reviews:
        if references[group_id] & eligible:
            result.add(by_key[key])
    return result


def treated_zero_ids(inventories, campaign):
    """Recognize old and new corrections without a persisted status or side effect."""
    if (
        CAPABILITY not in campaign.metadata.get("capabilities", [])
        or not campaign.inventory_complete
    ):
        return set()
    candidates = [
        row
        for row in inventories
        if explicit_zero(row)
        and row.project_code
        and row.fiscal_year is not None
        and (campaign.fiscal_year is None or row.fiscal_year == campaign.fiscal_year)
    ]
    corresponding = sage_correspondence_ids(candidates, campaign)
    return {
        row.pk
        for row in candidates
        if row.pk not in corresponding
        and not (getattr(row, "inventory_match", None) and row.inventory_match.active)
    }


def refresh_legacy_zero_projects(campaign, project_codes):
    """Upgrade only prepared, authorized projects containing old zero corrections.

    The version lives in the existing calculation JSON. No data migration or
    user resubmission is needed; both accounting entry points call this hook.
    """
    from .accounting import refresh_project
    from .accounting_models import AccountingProject

    affected = campaign.inventory.filter(
        present=True,
        project_code__in=project_codes,
        sage_missing_mask__gt=0,
        adjustment__active=True,
        adjustment__reason="AMOUNT",
        adjustment__amount=0,
    ).values("project_code")
    projects = AccountingProject.objects.filter(
        campaign=campaign,
        project_code__in=affected,
        data__prepared=True,
    ).filter(
        Q(data__zero_incomplete_version__isnull=True)
        | ~Q(data__zero_incomplete_version=POLICY_VERSION)
    )
    if not projects.exists():
        return False
    for project in list(projects.values_list("project_code", flat=True)):
        refresh_project(campaign, project)
    return True
