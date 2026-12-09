"""Partage exact d'une écriture : parcours HTTP, capacités et reprises réelles."""

import copy
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import skipUnless
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

from . import test_business as business_fixtures
from . import test_campaigns as fixtures
from .business import cancel_inventory_link, confirm_inventory_link, search_sage, selection_summary
from .models import CampaignAction, LineReview, ManualAllocation
from .partial_allocation import entry_balances


class PartialFixture:
    load = business_fixtures.BusinessTests.load

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.source_folder = TemporaryDirectory()
        root = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [
                str(root / ".venv/Scripts/python.exe"),
                "-m",
                "examples.partial_allocation_fixture",
                cls.source_folder.name,
            ],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if result.returncode:
            cls.source_folder.cleanup()
            raise RuntimeError(result.stdout + result.stderr)
        cls.records = [
            json.loads(line)
            for line in (Path(cls.source_folder.name) / "campaign.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]

    @classmethod
    def tearDownClass(cls):
        cls.source_folder.cleanup()
        super().tearDownClass()

    def setUp(self):
        fixtures.CampaignTests.setUp(self)
        self.project.code = "24PSE0C186"
        self.project.save(update_fields=["code"])
        self.campaign = self.load()

    def inventory(self, identifier="1762615"):
        return self.campaign.inventory.select_related(
            "campaign", "adjustment", "inventory_match"
        ).get(source_id=identifier)

    def entry(self):
        return self.campaign.sage_inventory.get(document="RWF0126060161")

    def confirm(self, identifier="1762615", amount="630", **options):
        row, entry = self.inventory(identifier), self.entry()
        return confirm_inventory_link(
            row.pk,
            self.user,
            entry_ids=[entry.pk],
            amounts={str(entry.pk): amount},
            comment="Part vérifiée",
            expected_version=row.business_version,
            **options,
        )


class PartialAllocationTests(PartialFixture, TestCase):
    def test_http_shares_entry_and_counts_sage_once(self):
        entry = self.entry()
        for identifier, amount, available in [
            ("1762615", "630", Decimal(945)),
            ("1762614", "945", Decimal(0)),
        ]:
            row = self.inventory(identifier)
            url = reverse("reconciliation:inventory-detail", args=[row.pk])
            response = self.client.get(url + "?mode=search")
            self.assertContains(response, "Montant à affecter")
            data = {
                "action": "preview",
                "version": row.business_version,
                "request_id": str(uuid4()),
                "entries": [entry.pk],
                f"allocation_{entry.pk}": amount,
            }
            response = self.client.post(url, data)
            self.assertContains(response, "Récapitulatif avant confirmation")
            self.assertContains(response, f'name="allocation_{entry.pk}"')
            self.assertEqual(
                ManualAllocation.objects.filter(active=True).count(),
                0 if identifier == "1762615" else 1,
            )
            response = self.client.post(
                url, {**data, "action": "confirm", "comment": "Part vérifiée"}
            )
            self.assertEqual(response.status_code, 302)
            other = self.inventory("1762614" if identifier == "1762615" else "1762615")
            balance = entry_balances(other, [entry])[entry.pk]
            # Le solde de remplacement réintègre uniquement sa propre part.
            self.assertEqual(balance, available if identifier == "1762615" else Decimal(630))
        self.assertEqual(
            sum(ManualAllocation.objects.filter(active=True).values_list("amount", flat=True)),
            Decimal(1575),
        )
        control = self.campaign.global_controls.get(key=entry.control_key)
        self.assertEqual(Decimal(control.current_data["confirmed_sent_total"]), Decimal(1575))
        self.assertEqual(Decimal(control.current_data["sage_total"]), Decimal(1575))
        self.assertEqual(control.current_data["state"], "EQUILIBRE")
        self.assertEqual(
            LineReview.objects.filter(campaign=self.campaign, state="VALIDATED").count(), 2
        )
        source = self.campaign.reviews.get(source__source_id="1762615").group.data
        self.assertEqual(source["matching_source_amounts"]["1762615"], "629.9999")
        self.assertEqual(entry.amount, Decimal(1575))

    def test_capacity_changes_between_preview_and_confirmation(self):
        row, entry = self.inventory("1762614"), self.entry()
        selection_summary(row, self.user, [entry.pk], amounts={str(entry.pk): "945"})
        self.confirm(amount="630.01")  # Dans la tolérance Atlas, mais réserve exactement 630,01.
        with self.assertRaisesMessage(ValidationError, "capacité"):
            self.confirm("1762614", "945")
        self.assertEqual(ManualAllocation.objects.filter(active=True).count(), 1)

    def test_entry_capacity_never_uses_piece_tolerance(self):
        self.confirm()
        for value in ["945.0001", "945.01", "-945", "0", "NaN", "945.0000000001"]:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                self.confirm("1762614", value)
        self.assertEqual(ManualAllocation.objects.filter(active=True).count(), 1)

    def test_revision_and_cancel_release_only_their_part(self):
        self.confirm()
        self.confirm("1762614", "945")
        before = list(ManualAllocation.objects.filter(active=True).values_list("pk", "amount"))
        with self.assertRaises(ValidationError):
            self.confirm(amount="630.01", replace_existing=True)
        self.assertEqual(
            list(ManualAllocation.objects.filter(active=True).values_list("pk", "amount")), before
        )
        self.confirm(amount="629.9999", replace_existing=True)
        row = self.inventory()
        cancel_inventory_link(
            row.pk, self.user, expected_version=row.business_version, comment="Annuler cette part"
        )
        self.assertEqual(
            list(ManualAllocation.objects.filter(active=True).values_list("amount", flat=True)),
            [Decimal(945)],
        )
        self.assertEqual(
            entry_balances(self.inventory(), [self.entry()])[self.entry().pk], Decimal(630)
        )

    def test_exact_precision_is_persisted_and_snapshot_uses_assigned_amount(self):
        self.confirm(amount="629.9999")
        self.assertEqual(ManualAllocation.objects.get(active=True).amount, Decimal("629.9999"))
        event = CampaignAction.objects.filter(kind="LINK").latest("pk")
        self.assertEqual(
            Decimal(event.after["link"]["allocations"][0]["amount"]), Decimal("629.9999")
        )

    def test_shared_parts_carry_to_unchanged_campaign(self):
        self.confirm()
        self.confirm("1762614", "945")
        self.campaign = self.load()
        parts = list(
            ManualAllocation.objects.filter(active=True, entry__campaign=self.campaign)
            .order_by("amount")
            .values_list("amount", flat=True)
        )
        self.assertEqual(
            parts,
            [Decimal(630), Decimal(945)],
            list(self.campaign.reviews.values_list("reasons", flat=True)),
        )
        self.assertEqual(self.campaign.reviews.filter(comparison="CARRIED").count(), 2)

    def test_changed_or_missing_source_requires_review(self):
        self.confirm()
        records = copy.deepcopy(self.records)
        for record in records:
            if record.get("type") == "sage_inventory":
                from reconciliation_contract.sage_inventory import inventory_record

                data = record["data"]
                record["data"] = inventory_record(
                    {**data["entry"], "amount": "1576"},
                    records[0]["sage_exclusions"],
                    source_fingerprint=data["source_fingerprint"],
                    attributes=data["attributes"],
                )
            if record.get("type") == "control":
                for entry in record["data"]["entries"]:
                    entry["amount"] = "1576"
        self.campaign = self.load(records)
        self.assertFalse(
            ManualAllocation.objects.filter(active=True, entry__campaign=self.campaign).exists()
        )
        self.assertTrue(self.inventory().business_events.filter(kind="CARRY_PENDING").exists())

    def test_bap_priority_filters_and_empty_reference(self):
        row = self.inventory()
        target = self.entry()
        # Ajouter assez de résultats de montant exact pour repousser la pièce au-delà d'une page.
        from .models import CampaignSageEntry

        variants = []
        for i in range(40):
            data = copy.deepcopy(target.data)
            data["attributes"]["Référence"] = "OTHER"
            variants.append(
                CampaignSageEntry(
                    campaign=self.campaign,
                    record_id=f"bench-{i}",
                    entry_ref=f"bench-{i}",
                    project_code=target.project_code,
                    fiscal_year=2026,
                    document=f"AAA-{i:03}",
                    amount=630,
                    control_key=target.control_key,
                    data=data,
                )
            )
        CampaignSageEntry.objects.bulk_create(variants)
        self.assertEqual(search_sage(row, self.user).first().pk, target.pk)
        self.assertFalse(search_sage(row, self.user, {"third_party": "RW_CENTRE_FIAT"}).exists())
        self.assertNotIn(
            target.pk, search_sage(row, self.user, {"amount": "630"}).values_list("pk", flat=True)
        )
        row.data["display_bap"] = ""
        self.assertNotEqual(search_sage(row, self.user).first().pk, target.pk)

    def test_missing_source_requires_review(self):
        self.confirm()
        records = [r for r in copy.deepcopy(self.records) if r.get("type") != "sage_inventory"]
        records[0]["load_quality"]["sage"]["rows_final"] = 0
        for record in records:
            if record.get("type") == "control":
                record["data"]["entries"] = []
        self.campaign = self.load(records)
        self.assertFalse(
            ManualAllocation.objects.filter(active=True, entry__campaign=self.campaign).exists()
        )
        self.assertTrue(self.inventory().business_events.filter(kind="CARRY_PENDING").exists())

    def test_refusal_releases_only_one_validated_part(self):
        self.confirm()
        self.confirm("1762614", "945")
        from .review import decide, signature

        line = LineReview.objects.select_related(
            "transaction__project", "group", "campaign", "inventory_link"
        ).get(campaign=self.campaign, transaction__source_id="1762615")
        decide(
            line.pk,
            self.user,
            state="REJECTED",
            values=line.values,
            comment="Refus de cette part",
            expected_version=line.version,
            expected_group_version=line.group.version,
            expected_source=signature(line),
            acknowledge=True,
        )
        self.assertEqual(
            list(ManualAllocation.objects.filter(active=True).values_list("amount", flat=True)),
            [Decimal(945)],
        )

    def test_multiple_selected_entries_keep_their_own_parts(self):
        from reconciliation_contract import digest
        from reconciliation_contract.sage_inventory import inventory_record

        records = copy.deepcopy(self.records)
        original = next(r["data"] for r in records if r.get("type") == "sage_inventory")
        entry = {**original["entry"], "line": "3", "amount": "500"}
        entry["ref"] = digest(
            [
                entry[k]
                for k in (
                    "project_code",
                    "fiscal_year",
                    "document",
                    "journal",
                    "line",
                    "analytic_line",
                )
            ]
        )
        data = inventory_record(entry, records[0]["sage_exclusions"])
        position = next(
            i for i, record in enumerate(records) if record.get("type") == "sage_inventory"
        )
        records.insert(position, {"type": "sage_inventory", "data": data})
        records[0]["load_quality"]["sage"]["rows_final"] += 1
        self.campaign = self.load(records)
        first = self.campaign.sage_inventory.get(amount=1575)
        second = self.campaign.sage_inventory.get(amount=500)
        row = self.inventory()
        amounts = {str(first.pk): "130", str(second.pk): "500"}
        summary = selection_summary(row, self.user, [first.pk, second.pk], amounts=amounts)
        self.assertEqual(summary["sage_total"], Decimal(630))
        confirm_inventory_link(
            row.pk,
            self.user,
            entry_ids=[first.pk, second.pk],
            amounts=amounts,
            expected_version=0,
            comment="Deux parts vérifiées",
        )
        parts = dict(ManualAllocation.objects.filter(active=True).values_list("entry_id", "amount"))
        self.assertEqual(parts, {first.pk: Decimal(130), second.pk: Decimal(500)})
        balances = entry_balances(self.inventory("1762614"), [first, second])
        self.assertEqual(balances, {first.pk: Decimal(1445), second.pk: Decimal(0)})

    def test_negative_parts_preserve_signed_capacity(self):
        from reconciliation_contract.sage_inventory import inventory_record

        records = copy.deepcopy(self.records)
        for record in records:
            if record.get("type") == "inventory":
                raw = record["atlas"]
                raw["Total charges projet (€)"] = str(-Decimal(raw["Total charges projet (€)"]))
            if record.get("type") == "proposal":
                for raw in record["atlas"]:
                    raw["Total charges projet (€)"] = str(-Decimal(raw["Total charges projet (€)"]))
            if record.get("type") == "sage_inventory":
                data = record["data"]
                record["data"] = inventory_record(
                    {**data["entry"], "amount": "-1575"},
                    records[0]["sage_exclusions"],
                    source_fingerprint=data["source_fingerprint"],
                    attributes=data["attributes"],
                )
            if record.get("type") == "control":
                for entry in record["data"]["entries"]:
                    entry["amount"] = "-1575"
        self.campaign = self.load(records)
        self.confirm(amount="-630")
        self.assertEqual(
            entry_balances(self.inventory("1762614"), [self.entry()])[self.entry().pk],
            Decimal(-945),
        )
        self.confirm("1762614", "-945")
        control = self.campaign.global_controls.get(key=self.entry().control_key)
        self.assertEqual(control.current_data["state"], "EQUILIBRE")


@skipUnless(connection.vendor == "postgresql", "Verrous réels PostgreSQL requis")
class ConcurrentPartialAllocationTests(PartialFixture, TransactionTestCase):
    def test_two_confirmations_cannot_consume_the_same_balance(self):
        from accounts.models import User

        from .business import correct_inventory

        entry = self.entry()
        versions = {}
        for identifier in ("1762615", "1762614"):
            row = self.inventory(identifier)
            row = correct_inventory(
                row.pk, self.user, reason="AMOUNT", amount="1000", expected_version=0
            )
            versions[row.pk] = row.business_version
            selection_summary(row, self.user, [entry.pk], amounts={str(entry.pk): "1000"})
        barrier = Barrier(2)

        def attempt(pk):
            connections.close_all()
            try:
                actor = User.objects.get(pk=self.user.pk)
                barrier.wait(timeout=10)
                try:
                    confirm_inventory_link(
                        pk,
                        actor,
                        entry_ids=[entry.pk],
                        amounts={str(entry.pk): "1000"},
                        expected_version=versions[pk],
                        comment="Confirmation concurrente",
                    )
                    return "OK"
                except ValidationError:
                    return "CONFLICT"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(attempt, versions)), ["OK", "CONFLICT"])
        self.assertEqual(
            sum(ManualAllocation.objects.filter(active=True).values_list("amount", flat=True)),
            Decimal(1000),
        )
