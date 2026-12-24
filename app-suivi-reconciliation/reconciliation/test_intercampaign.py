"""Recette intercampagnes sur les décisions réelles du lot 1."""

import json
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase
from django.urls import reverse
from reconciliation_contract import control_identity, snapshot
from reconciliation_contract.sage_inventory import inventory_record

from . import test_review_operation as fixtures
from .models import (
    AtlasAdjustment,
    Campaign,
    CampaignAction,
    CampaignInventory,
    ControlContribution,
)
from .reexamination import pending_event
from .reexamination_resolution import resolve_reexamination
from .review import is_current
from .review_import import import_bundle
from .review_operation import confirm_individual
from .test_sage_inventory import sign_records


class IntercampaignTests(TestCase):
    setUp = fixtures.ReviewOperationTests.setUp
    bundle = fixtures.ReviewOperationTests.bundle
    load = fixtures.ReviewOperationTests.load
    individual_request = fixtures.ReviewOperationTests.individual_request

    def validated(self):
        line = self.load(amounts=("2200",), proof_amounts=("2000",), lot2=True)
        return confirm_individual(line.pk, self.user, **self.individual_request(line, "2000"))

    def next_campaign(self, change=None):
        path = Path(self.folder.name) / "campaign.jsonl"
        records = [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]
        records[0]["name"] += " nouvelle"
        if change:
            change(records)
        from reconciliation_contract.atlas_context import ATLAS_CONTEXT

        from .campaigns import normalize_inventory

        accounted = [
            normalize_inventory(r["atlas"], extended=True)
            for r in records
            if r.get("type") == "inventory" and r["atlas"]["Statut BAP"] == "Comptabilisé"
        ]
        accounted = [
            {k: v for k, v in row.items() if k not in ATLAS_CONTEXT.values()} for row in accounted
        ]
        sage = [r["data"]["entry"] for r in records if r.get("type") == "sage_inventory"]
        for r in records:
            if r.get("type") == "control":
                identity = r["data"]["identity"]
                r["data"] = snapshot(
                    identity,
                    [a for a in accounted if control_identity(a) == identity],
                    [e for e in sage if control_identity(e, sage=True) == identity],
                    amount_field=records[0]["amount_field"],
                )
        records[-1]["complete"] = sum(r.get("type") == "proposal" for r in records)
        records[-1]["inventory_count"] = sum(r.get("type") == "inventory" for r in records)
        records[-1]["control_statuses"] = {
            status: sum(
                r.get("type") == "control" and r["data"]["status"] == status for r in records
            )
            for status in {r["data"]["status"] for r in records if r.get("type") == "control"}
        }
        sign_records(records)
        path.write_text("\n".join(json.dumps(row) for row in records), encoding="utf-8")
        import_bundle(path)
        return Campaign.objects.get(is_current=True)

    def test_corrected_validation_carried_and_idempotent(self):
        line = self.validated()
        origin, actor, date = line.validation_origin_id, line.updated_by_id, line.validated_at
        campaign = self.next_campaign()
        line.refresh_from_db()
        self.assertTrue(is_current(line))
        self.assertEqual(
            (line.state, line.validation_origin_id, line.updated_by_id, line.validated_at),
            ("VALIDATED", origin, actor, date),
        )
        self.assertEqual(campaign.inventory.get().adjustment.amount, Decimal("2000"))
        self.assertEqual(
            ControlContribution.objects.get(control__campaign=campaign).amount, Decimal("2000")
        )
        self.assertEqual(campaign.accounting_projects.get().gap, Decimal(0))
        self.assertIsNone(pending_event(campaign.inventory.get()))
        from .business_carry import carry_business_actions

        before = CampaignAction.objects.count()
        carry_business_actions(campaign)
        self.assertEqual(CampaignAction.objects.count(), before)

    def test_absorbed_correction_preserves_validation(self):
        line = self.validated()

        def change(records):
            for record in records:
                rows = (
                    [record["atlas"]]
                    if record.get("type") == "inventory"
                    else record.get("atlas", [])
                )
                for row in rows:
                    row["Total charges projet (€)"] = "2000"

        campaign = self.next_campaign(change)
        line.refresh_from_db()
        self.assertEqual(line.state, "VALIDATED")
        self.assertTrue(is_current(line))
        self.assertFalse(
            AtlasAdjustment.objects.filter(inventory__campaign=campaign, active=True).exists()
        )
        self.assertTrue(
            campaign.inventory.get().business_events.get(kind="CARRY").after["correction_absorbed"]
        )

    def test_changed_atlas_suspends_both_and_keeps_history(self):
        line = self.validated()
        old_campaign = line.campaign

        def change(records):
            for record in records:
                rows = (
                    [record["atlas"]]
                    if record.get("type") == "inventory"
                    else record.get("atlas", [])
                )
                for row in rows:
                    row["Total charges projet (€)"] = "2150"

        campaign = self.next_campaign(change)
        inventory = campaign.inventory.get()
        self.assertIsNotNone(pending_event(inventory))
        self.assertFalse(AtlasAdjustment.objects.filter(inventory=inventory, active=True).exists())
        self.assertFalse(ControlContribution.objects.filter(control__campaign=campaign).exists())
        self.assertTrue(old_campaign.inventory.get().adjustment.active)
        self.assertTrue(old_campaign.reviews.get().decision["current"])

    def changed_atlas(self):
        self.validated()

        def change(records):
            for record in records:
                rows = (
                    [record["atlas"]]
                    if record.get("type") == "inventory"
                    else record.get("atlas", [])
                )
                for row in rows:
                    row["Total charges projet (€)"] = "2150"

        campaign = self.next_campaign(change)
        return campaign.inventory.get()

    def resolution(self, inventory, **changes):
        values = dict(
            version=inventory.business_version,
            pending_id=pending_event(inventory).pk,
            request_id=uuid4(),
            comment="Réexamen justifié",
            correction_action="KEEP",
            review_action="PREVIOUS",
        )
        return {**values, **changes}

    def test_explicit_resolution_and_http_visibility_and_replay(self):
        inventory = self.changed_atlas()
        url = reverse("reconciliation:inventory-detail", args=[inventory.pk])
        response = self.client.get(url)
        self.assertContains(response, "Comment souhaitez-vous traiter cette ligne ?")
        queue = reverse("reconciliation:reviews") + "?state=REEXAMINE"
        self.assertEqual(self.client.get(queue).context["page"].paginator.count, 1)
        request = self.resolution(inventory)
        resolved = resolve_reexamination(inventory.pk, self.user, **request)
        self.assertIsNone(pending_event(resolved))
        self.assertEqual(self.client.get(queue).context["page"].paginator.count, 0)
        self.assertEqual(resolved.adjustment.amount, Decimal("2000"))
        before = CampaignAction.objects.count()
        resolve_reexamination(inventory.pk, self.user, **request)
        self.assertEqual(CampaignAction.objects.count(), before)
        with self.assertRaises(ValidationError):
            resolve_reexamination(inventory.pk, self.user, **{**request, "comment": "Autre motif"})

    def test_resolution_failure_rolls_back_correction_and_keeps_alert(self):
        inventory = self.changed_atlas()
        request = self.resolution(inventory)
        before = inventory.business_version
        with patch(
            "reconciliation.intercampaign._restore_line", side_effect=ValidationError("Échec")
        ):
            with self.assertRaises(ValidationError):
                resolve_reexamination(inventory.pk, self.user, **request)
        inventory.refresh_from_db()
        self.assertEqual(inventory.business_version, before)
        self.assertIsNotNone(pending_event(inventory))
        self.assertFalse(AtlasAdjustment.objects.filter(inventory=inventory).exists())
        self.assertFalse(
            ControlContribution.objects.filter(control__campaign=inventory.campaign).exists()
        )

    def test_secondary_change_preserves_correction_and_validation(self):
        line = self.validated()

        def change(records):
            for record in records:
                rows = (
                    [record["atlas"]]
                    if record.get("type") == "inventory"
                    else record.get("atlas", [])
                )
                for row in rows:
                    row["Libellé projet"] = "Présentation mise à jour"

        campaign = self.next_campaign(change)
        line.refresh_from_db()
        self.assertTrue(is_current(line))
        self.assertIsNone(pending_event(campaign.inventory.get()))

    def test_changed_sage_keeps_atlas_correction_but_not_confirmation(self):
        self.validated()

        def change(records):
            for r in records:
                if r.get("type") == "proposal":
                    for candidate in r["evidence"]:
                        for raw in candidate["rows"]:
                            raw["Libellé pièce"] = "Pièce modifiée, montant identique"
                if r.get("type") == "sage_inventory":
                    entry = dict(r["data"]["entry"])
                    entry["label"] = "Pièce modifiée, montant identique"
                    entry["original_label"] = "Pièce modifiée, montant identique"
                    r["data"] = inventory_record(entry, records[0]["sage_exclusions"])

        campaign = self.next_campaign(change)
        inventory = campaign.inventory.get()
        self.assertEqual(inventory.adjustment.amount, Decimal("2000"))
        self.assertIsNotNone(pending_event(inventory))
        self.assertFalse(ControlContribution.objects.filter(control__campaign=campaign).exists())

    def test_group_only_incompatible_member_is_suspended(self):
        from .review_operation import confirm_group_corrections

        line = self.load(amounts=("50", "50"), lot2=True)
        request = fixtures.ReviewOperationTests.request(self, line, ["50", "50"])
        confirm_group_corrections(line.pk, self.user, **request)

        def change(records):
            for record in records:
                rows = (
                    [record["atlas"]]
                    if record.get("type") == "inventory"
                    else record.get("atlas", [])
                )
                for row in rows:
                    if row["Id"] == "1":
                        row["Total charges projet (€)"] = "60"

        campaign = self.next_campaign(change)
        inventory = {row.source_id: row for row in campaign.inventory.all()}
        self.assertIsNotNone(pending_event(inventory["1"]))
        self.assertIsNone(pending_event(inventory["2"]))
        self.assertEqual(ControlContribution.objects.filter(control__campaign=campaign).count(), 1)
        self.assertEqual(
            Decimal(campaign.global_controls.get().current_data["confirmed_sent_total"]),
            Decimal("50"),
        )

    def test_pending_continues_and_cannot_be_bypassed_by_old_actions(self):
        inventory = self.changed_atlas()
        from .business import correct_inventory

        with self.assertRaises(ValidationError):
            correct_inventory(
                inventory.pk,
                self.user,
                reason="AMOUNT",
                amount="2000",
                expected_version=inventory.business_version,
                comment="Tentative hors résolution",
            )
        campaign = self.next_campaign()
        event = pending_event(campaign.inventory.get())
        self.assertIsNotNone(event)
        self.assertEqual(event.after["source"]["total_project_charges"], "2200.00")

    def test_resolution_to_source_without_confirmation_and_missing_reason(self):
        inventory = self.changed_atlas()
        request = self.resolution(inventory, correction_action="SOURCE", review_action="NONE")
        with self.assertRaises(ValidationError):
            resolve_reexamination(inventory.pk, self.user, **{**request, "comment": "  "})
        resolved = resolve_reexamination(inventory.pk, self.user, **request)
        self.assertIsNone(pending_event(resolved))
        self.assertFalse(AtlasAdjustment.objects.filter(inventory=resolved, active=True).exists())
        self.assertFalse(
            ControlContribution.objects.filter(control__campaign=resolved.campaign).exists()
        )
        self.assertEqual(resolved.data["total_project_charges"], "2150.00")

    def test_return_after_absence_uses_historical_proofs(self):
        self.validated()
        path = Path(self.folder.name) / "campaign.jsonl"
        original = [json.loads(row) for row in path.read_text(encoding="utf-8").splitlines()]

        def absent(records):
            records[:] = [r for r in records if r.get("type") not in ("inventory", "proposal")]

        missing = self.next_campaign(absent)
        self.assertFalse(missing.inventory.filter(present=True).exists())

        def returned(records):
            records[:] = original
            records[0]["name"] = "Réapparition contrôlée"

        current = self.next_campaign(returned)
        self.assertEqual(current.inventory.get().adjustment.amount, Decimal("2000"))
        self.assertEqual(ControlContribution.objects.filter(control__campaign=current).count(), 1)

    def test_inactive_author_and_portfolio_protection(self):
        self.validated()
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        current = self.next_campaign()
        self.assertFalse(AtlasAdjustment.objects.filter(inventory__campaign=current).exists())
        self.assertIsNotNone(pending_event(current.inventory.get()))
        self.user.is_active = True
        self.user.save(update_fields=["is_active"])
        from projects.models import ProjectPortfolio

        ProjectPortfolio.objects.filter(user=self.user).delete()
        self.assertEqual(
            self.client.get(
                reverse("reconciliation:inventory-detail", args=[current.inventory.get().pk])
            ).status_code,
            404,
        )

    def test_import_failure_preserves_previous_campaign_and_decisions(self):
        line = self.validated()
        old = line.campaign
        old_count = CampaignAction.objects.count()
        with patch(
            "reconciliation.intercampaign.recalculate",
            side_effect=ValidationError("Échec finalisation"),
        ):
            with self.assertRaises(ValidationError):
                self.next_campaign()
        self.assertEqual(Campaign.objects.get(is_current=True).pk, old.pk)
        self.assertEqual(CampaignAction.objects.count(), old_count)
        self.assertTrue(old.reviews.get().decision["current"])

    def test_historical_details_are_hidden_outside_authorized_portfolio(self):
        secret = "CONFIDENTIEL-HORS-PORTEFEUILLE"
        create = CampaignAction.objects.create

        def create_private_pending(**kwargs):
            # Préparer la fixture avant le scellement, comme un nouvel événement.
            if kwargs.get("kind") == "CARRY_PENDING":
                after = kwargs["after"]
                old_source = {**after["source"], "project_code": "PRIVATE"}
                private = CampaignInventory.objects.create(
                    campaign_id=after["origin_campaign"],
                    business_key="PRIVATE::2026::1", project_code="PRIVATE",
                    fiscal_year=2026, source_id="1", data=old_source,
                )
                after.update(source=old_source, origin_inventory=private.pk)
                after["adjustment"]["comment"] = secret
                after["link"] = {"allocations": [{"document": secret, "amount": "2000"}]}
            return create(**kwargs)

        with patch.object(CampaignAction.objects, "create", side_effect=create_private_pending):
            inventory = self.changed_atlas()
        event = pending_event(inventory)
        response = self.client.get(reverse("reconciliation:inventory-detail", args=[inventory.pk]))
        self.assertNotContains(response, secret)
        self.assertNotContains(response, "Reconduire explicitement la correction précédente")
        with self.assertRaises(PermissionDenied):
            resolve_reexamination(inventory.pk, self.user, **self.resolution(inventory))
        event.refresh_from_db()
        self.assertEqual(event.after["adjustment"]["comment"], secret)

    def test_accounted_transition_without_previous_decision_has_no_alert(self):
        self.load(amounts=("2200",), proof_amounts=("2000",), lot2=True)

        def change(records):
            for record in records:
                if record.get("type") == "inventory":
                    record["atlas"].update(
                        {
                            "Statut BAP": "Comptabilisé",
                            "Total charges SAGE (€)": "2000",
                            "N° pièce SAGE": "D",
                            "Date comptable": "2026-01-01",
                        }
                    )
            records[:] = [record for record in records if record.get("type") != "proposal"]

        campaign = self.next_campaign(change)
        self.assertIsNone(pending_event(campaign.inventory.get()))
        self.assertEqual(campaign.accounting_projects.get().gap, Decimal(0))

    def test_http_new_selection_resolves_with_current_user_provenance(self):
        inventory = self.changed_atlas()
        event = pending_event(inventory)
        entry = inventory.campaign.sage_inventory.get()
        response = self.client.post(
            reverse("reconciliation:inventory-detail", args=[inventory.pk]),
            {
                "action": "resolve_reexamination",
                "version": inventory.business_version,
                "pending_id": event.pk,
                "request_id": str(uuid4()),
                "comment": "Nouvelles preuves vérifiées",
                "correction_action": "KEEP",
                "review_action": "SELECT",
                "entries": [entry.pk],
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(pending_event(inventory))
        self.assertEqual(inventory.campaign.accounting_projects.get().gap, Decimal(0))

    def test_accounted_transition_preserves_current_accounting_and_alert(self):
        self.validated()

        def change(records):
            for r in records:
                if r.get("type") == "inventory":
                    r["atlas"].update(
                        {
                            "Statut BAP": "Comptabilisé",
                            "Total charges SAGE (€)": "2000",
                            "Total charges projet (€)": "2000",
                            "N° pièce SAGE": "D",
                            "Date comptable": "2026-01-01",
                        }
                    )
            records[:] = [r for r in records if r.get("type") != "proposal"]

        campaign = self.next_campaign(change)
        inventory = campaign.inventory.get()
        self.assertIsNotNone(pending_event(inventory))
        self.assertFalse(AtlasAdjustment.objects.filter(inventory=inventory).exists())
        data = campaign.global_controls.get().current_data or campaign.global_controls.get().data
        self.assertEqual(Decimal(data["accounted_total"]), Decimal("2000"))
        self.assertEqual(Decimal(data["confirmed_sent_total"]), Decimal(0))
        self.assertEqual(campaign.accounting_projects.get().gap, Decimal(0))
        self.assertContains(
            self.client.get(reverse("reconciliation:reviews") + "?state=REEXAMINE"), "Comptabilisé"
        )
