"""Authorized Atlas links for the exact Sage entries on one candidate page."""

from django.urls import reverse
from reconciliation_contract import money

from imports_app.services import build_business_key

from .business import contribution_is_current, retained_amount
from .campaign_views import inventory_for
from .incomplete_accounting import current_manual_link
from .models import (
    CampaignGlobalControl,
    ControlContribution,
    ManualAllocation,
    ReconciliationTransaction,
)


def attach_validated_assignments(entries, campaign, user):
    entries = list(entries)
    if not entries:
        return
    controls = {
        control.key: control.current_data or control.data
        for control in CampaignGlobalControl.objects.filter(
            campaign=campaign, key__in={entry.control_key for entry in entries}
        )
    }
    links = {entry.pk: {} for entry in entries}
    by_ref = {}
    for entry in entries:
        by_ref.setdefault((entry.control_key, entry.entry_ref), []).append(entry.pk)
    authorized = inventory_for(user).filter(campaign=campaign, present=True)
    allocations = ManualAllocation.objects.filter(
        entry_id__in=links,
        active=True,
        link__active=True,
        link__inventory__in=authorized,
    ).select_related(
        "link__inventory__campaign",
        "link__inventory__adjustment",
        "link__inventory__inventory_match",
    )
    for allocation in allocations:
        inventory = allocation.link.inventory
        if current_manual_link(inventory):
            links[allocation.entry_id][inventory.business_key] = {
                "number": inventory.source_id,
                "url": reverse("reconciliation:inventory-detail", args=[inventory.pk]),
                "amount": allocation.amount,
            }
    contributions = list(
        ControlContribution.objects.filter(
            control__campaign=campaign,
            control__key__in={entry.control_key for entry in entries},
            line__state="VALIDATED",
            line__transaction__in=ReconciliationTransaction.objects.visible_for(user),
        ).select_related(
            "control",
            "line__group",
            "line__campaign",
            "line__inventory_link",
            "line__transaction__project",
        )
    )
    bases = {
        row.business_key: row
        for row in authorized.filter(
            business_key__in={item.line.transaction.business_key for item in contributions}
        ).select_related("adjustment")
    }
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
                    "amount": contribution.amount if len(contribution.entries) == 1 else None,
                    "collective": len(contribution.entries) != 1,
                }
    # Accounted sources consume capacity without an explicit allocation record.
    # Recover the association from effective control identities, never labels.
    identities = {
        tuple(identity) for data in controls.values() for identity in data.get("atlas_ids", [])
    }
    accounted = {
        (row.project_code, row.fiscal_year, row.source_id): row
        for row in authorized.filter(
            business_key__in={
                build_business_key(project, number, year) for project, year, number in identities
            }
        ).select_related("campaign", "adjustment", "inventory_match")
    }
    for entry in entries:
        data = controls.get(entry.control_key, {})
        if (
            data.get("accounted_state") in ("EQUILIBRE", "ECART")
            and not data.get("accounted_reasons")
            and entry.entry_ref in data.get("sage_refs", [])
        ):
            collective = len(data.get("sage_refs", [])) != 1
            for identity in data.get("atlas_ids", []):
                inventory = accounted.get(tuple(identity))
                if (
                    inventory is None
                    or inventory.business_key in links[entry.pk]
                    or getattr(inventory, "inventory_match", None) is not None
                ):
                    continue
                links[entry.pk][inventory.business_key] = {
                    "number": inventory.source_id,
                    "url": reverse("reconciliation:inventory-detail", args=[inventory.pk]),
                    "amount": retained_amount(inventory) if not collective else None,
                    "collective": collective,
                }
        entry.validated_assignments = sorted(
            links[entry.pk].values(), key=lambda item: item["number"]
        )
        entry.assignment_note = ""
        values = [
            money(data.get(key))
            for key in ("sage_total", "accounted_total", "confirmed_sent_total")
        ]
        if (
            not entry.validated_assignments
            and data.get("state") not in ("INDETERMINE", "EXCLU")
            and all(value is not None for value in values)
        ):
            sage, accounted_total, sent = values
            if sage - accounted_total - sent == 0:
                entry.assignment_note = (
                    "Capacité nette à 0 €"
                    if sage == accounted_total == sent == 0
                    and not data.get("atlas_ids")
                    and not data.get("confirmed_allocations")
                    else "Détail des affectations indisponible"
                )
