"""Diagnostic en lecture seule du cas -124,75 € sur simulation_work locale."""

import json
from pathlib import Path

from simulation_preprod import setup

setup()
from accounts.models import User
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor
from reconciliation.business import retained_amount, source_amount
from reconciliation.models import CampaignAction, CampaignInventory
from reconciliation.reexamination_resolution import ReexaminationForm
from reconciliation.reexamination_ui import presentation

with transaction.atomic():
    with connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute("""SELECT id FROM reconciliation_campaigninventory
            WHERE campaign_id = (SELECT id FROM reconciliation_campaign WHERE is_current)
            AND data->>'total_project_charges' IS NOT NULL
            AND (data->>'total_project_charges')::numeric = -124.75""")
        ids = [row[0] for row in cursor.fetchall()]
    rows = []
    for event in CampaignAction.objects.filter(
        kind="CARRY_PENDING", inventory_id__in=ids
    ).select_related("inventory__adjustment"):
        inventory = event.inventory
        old = CampaignInventory.objects.select_related("campaign", "adjustment").get(
            pk=event.after["origin_inventory"]
        )
        adjustment = getattr(inventory, "adjustment", None)
        user = (
            User.objects.filter(is_active=True, is_superuser=True).first()
            or User.objects.filter(is_active=True, is_staff=True).first()
        )
        ui = None
        if user:
            form = ReexaminationForm(inventory=inventory, pending=event)
            ui = presentation(inventory, event, user, form, True, False, None)
            assert (
                ui["correction"]["before"] is None and ui["correction"]["after"] is None
            )
        rows.append(
            {
                "inventory": inventory.pk,
                "business_key": inventory.business_key,
                "origin_inventory": old.pk,
                "previous_source": source_amount(old),
                "current_source": source_amount(inventory),
                "previous_adjustment": event.after.get("adjustment"),
                "current_adjustment": {
                    "active": adjustment.active,
                    "reason": adjustment.reason,
                    "amount": adjustment.amount,
                }
                if adjustment
                else None,
                "retained": retained_amount(inventory),
                "reasons": event.after.get("reasons"),
                "previous_sage": event.after.get("decision", {})
                .get("effective", {})
                .get("amount"),
                "display_correction": ui["correction"] if ui else None,
                "previous_available": ui["previous"]["available"] if ui else None,
            }
        )
    executor = MigrationExecutor(connection)
    migrations = executor.migration_plan(executor.loader.graph.leaf_nodes())
    result = {
        "database": connection.settings_dict["NAME"],
        "mode": "READ ONLY",
        "matches": rows,
        "pending_migrations": [str(m) for m, _ in migrations],
    }
out = Path(__file__).resolve().parents[1] / ".work_app/recette-ux-reexamen"
out.mkdir(parents=True, exist_ok=True)
(out / "diagnostic.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
)
print(json.dumps(result, ensure_ascii=True, default=str))
