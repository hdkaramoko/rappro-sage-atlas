"""Authorized Atlas links for the exact Sage entries on one candidate page."""

from django.urls import reverse

from .business import contribution_is_current
from .campaign_views import inventory_for
from .incomplete_accounting import current_manual_link
from .models import ControlContribution, ManualAllocation, ReconciliationTransaction


def attach_validated_assignments(entries, campaign, user):
    entries = list(entries)
    links = {entry.pk: {} for entry in entries}
    by_ref = {}
    for entry in entries:
        by_ref.setdefault((entry.control_key, entry.entry_ref), []).append(entry.pk)
    authorized = inventory_for(user).filter(campaign=campaign, present=True)
    allocations = ManualAllocation.objects.filter(
        entry_id__in=links, active=True, link__active=True,
        link__inventory__in=authorized,
    ).select_related("link__inventory__campaign", "link__inventory__adjustment", "link__inventory__inventory_match")
    for allocation in allocations:
        inventory = allocation.link.inventory
        if current_manual_link(inventory):
            links[allocation.entry_id][inventory.business_key] = {
                "number": inventory.source_id,
                "url": reverse("reconciliation:inventory-detail", args=[inventory.pk]),
            }
    contributions = list(ControlContribution.objects.filter(
        control__campaign=campaign, control__key__in={entry.control_key for entry in entries},
        line__state="VALIDATED",
        line__transaction__in=ReconciliationTransaction.objects.visible_for(user),
    ).select_related("control", "line__group", "line__campaign", "line__inventory_link", "line__transaction__project"))
    bases = {row.business_key: row for row in authorized.filter(
        business_key__in={item.line.transaction.business_key for item in contributions}
    ).select_related("adjustment")}
    for contribution in contributions:
        line = contribution.line
        base = bases.get(line.transaction.business_key)
        if base is None or not contribution_is_current(contribution, base):
            continue
        for ref in contribution.entries:
            for entry_id in by_ref.get((contribution.control.key, ref), []):
                links[entry_id][base.business_key] = {
                    "number": line.transaction.source_id,
                    "url": reverse("reconciliation:review-detail", args=[line.pk]),
                }
    for entry in entries:
        entry.validated_assignments = sorted(links[entry.pk].values(), key=lambda item: item["number"])
