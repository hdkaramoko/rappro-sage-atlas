"""Intégration courte SQLite/PostgreSQL, corrections, cadrage et priorité humaine."""

from decimal import Decimal
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from reconciliation_contract import control_identity, digest, entry_from_sage, snapshot
from reconciliation_contract.odg import POLICY
from reconciliation_contract.ods_party import party_scope
from reconciliation_contract.sage_inventory import CAPABILITY, exclusion_policy, inventory_record

from accounts.models import User
from projects.models import Project
from .accounting import refresh_project
from .business import cancel_inventory_link, confirm_inventory_link, correct_inventory, recalculate
from .global_control import campaign_controls, initialize_controls
from .models import Campaign, CampaignInventory, CampaignSageEntry, LineReview, ManualAllocation
from .odg import apply_odg_cascade


class OdgTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("odg-admin", is_staff=True)
        Project.objects.create(code="P", label="Projet")
        self.campaign = Campaign.objects.create(name="ODG", scope="test", fiscal_year=2026,
            is_current=True, metadata={"capabilities": [CAPABILITY], "amount_field": "total_sage_charges",
            "tolerance": "0.01", "ods_party_policy": "missing-equivalent-v1", "sage_exclusions": exclusion_policy()})

    def source(self, id="A", amount="100", document="ODG001", party="FOO", label="Mission été"):
        data = dict(project_code="P", fiscal_year=2026, source_id=id, bap_status="Comptabilisé",
            sage_document_number=document, accounting_date="2026-01-01", sage_third_party_code=party,
            sage_label=label, atlas_label="", total_sage_charges=amount, total_project_charges=amount)
        with party_scope(True):
            key = digest(control_identity(data))
        return CampaignInventory.objects.create(campaign=self.campaign, business_key=f"P:2026:{id}",
            project_code="P", fiscal_year=2026, source_id=id, data=data, control_key=key)

    def entry(self, line="1", amount="100", document="ODG001", party="FOO", label="mission ete"):
        entry = entry_from_sage({"Projet": "P", "Numéro pièce": document, "Date comptable": "2026-01-01",
            "Journal": document[:3], "N° de ligne comptable": line, "N° de ligne Analytique": "1",
            "Code Tiers - Tiers doc Orig": party, "Libellé pièce": label, "Devise": "EUR",
            "Charges (Dépenses)": amount})
        with party_scope(True):
            data = inventory_record(entry, exclusion_policy())
        return CampaignSageEntry.objects.create(campaign=self.campaign, project_code="P", fiscal_year=2026,
            document=document, control_key=data["control_key"], entry_ref=entry["ref"], record_id=data["record_id"],
            amount=Decimal(amount), data=data)

    def activate(self):
        initialize_controls(self.campaign)
        return apply_odg_cascade(self.campaign)

    def test_empty_ods_controls_are_retired_after_odg_cascade(self):
        source = self.source(party="", label="")
        entry = self.entry(party="NA", label="")
        source_data, entry_data = source.data, entry.data
        initialize_controls(self.campaign)
        originals = {c.key: c.data for c in self.campaign.global_controls.all()}
        self.campaign.global_controls.update(has_pending=True, sage_incomplete_count=1)
        result = apply_odg_cascade(self.campaign)
        self.assertEqual(result["matched"], 1)
        for key, initial in originals.items():
            control = self.campaign.global_controls.get(key=key)
            self.assertEqual(control.data, initial)
            self.assertTrue(control.current_data["odg_retired"])
            self.assertTrue(control.odg_retired)
            self.assertFalse(control.has_pending)
            self.assertEqual(control.sage_incomplete_count, 0)
            self.assertEqual(control.current_data["atlas_count"], 0)
            self.assertEqual(control.current_data["sage_count"], 0)
            self.assertFalse(control.current_data["auto_validated"])
            self.assertEqual(control.current_data["signature"], digest({
                k: v for k, v in control.current_data.items() if k != "signature"}))
        source.refresh_from_db()
        entry.refresh_from_db()
        self.assertEqual((source.data, entry.data), (source_data, entry_data))
        self.assertEqual(source.control_key, entry.control_key)
        self.assertEqual(len(list(campaign_controls(self.campaign))), 1)
        accounting = refresh_project(self.campaign, "P")
        self.assertEqual((accounting.atlas, accounting.sage), (Decimal("100"), Decimal("100")))
        self.assertEqual(self.campaign.accounting_groups.count(), 1)
        versions = dict(self.campaign.global_controls.values_list("key", "current_version"))
        self.assertEqual(apply_odg_cascade(self.campaign), result)
        self.assertEqual(dict(self.campaign.global_controls.values_list("key", "current_version")), versions)
        self.client.force_login(self.user)
        response = self.client.get(reverse("reconciliation:reviews"), {"view": "controls"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["page"].paginator.object_list.filter(key__in=originals).exists())

    def test_partially_consumed_control_keeps_residual_atlas_amount(self):
        source = self.source()
        self.source("B", "20")
        self.entry()
        old_key = source.control_key
        self.assertEqual(self.activate()["matched"], 1)
        residual = self.campaign.global_controls.get(key=old_key)
        self.assertFalse(residual.odg_retired)
        self.assertEqual(residual.current_data["atlas_count"], 1)
        self.assertEqual(Decimal(residual.current_data["accounted_total"]), Decimal("20"))
        accounting = refresh_project(self.campaign, "P")
        self.assertEqual((accounting.atlas, accounting.sage), (Decimal("120"), Decimal("100")))

    def test_partially_consumed_control_keeps_residual_sage_amount(self):
        self.source()
        entry = self.entry()
        self.entry("2", "20")
        self.assertEqual(self.activate()["matched"], 1)
        residual = self.campaign.global_controls.get(key=entry.control_key)
        self.assertFalse(residual.odg_retired)
        self.assertEqual(residual.current_data["sage_count"], 1)
        self.assertEqual(Decimal(residual.current_data["sage_total"]), Decimal("20"))
        accounting = refresh_project(self.campaign, "P")
        self.assertEqual((accounting.atlas, accounting.sage), (Decimal("100"), Decimal("120")))

    def test_manual_ods_link_retires_empty_key_and_cancellation_reactivates_it(self):
        source = self.source(document="ODS001", label="")
        entry = self.entry(document="ODS002", label="Choisie")
        initialize_controls(self.campaign)
        initial = self.campaign.global_controls.get(key=source.control_key).data
        confirm_inventory_link(source.pk, self.user, entry_ids=[entry.pk], comment="Association ODS",
                               expected_version=0)
        old = self.campaign.global_controls.get(key=source.control_key)
        self.assertEqual(old.data, initial)
        self.assertTrue(old.odg_retired)
        projected = {data["key"]: data for data in campaign_controls(self.campaign)}
        self.assertTrue(projected[source.control_key]["odg_retired"])
        version = old.current_version
        recalculate(self.campaign, {source.control_key})
        old.refresh_from_db()
        self.assertEqual(old.current_version, version)
        accounting = refresh_project(self.campaign, "P")
        self.assertEqual((accounting.atlas, accounting.sage), (Decimal("100"), Decimal("100")))
        cancel_inventory_link(source.pk, self.user, comment="Annulation", expected_version=1)
        old.refresh_from_db()
        self.assertFalse(old.odg_retired)
        self.assertEqual(old.current_data["atlas_count"], 1)
        self.assertFalse(ManualAllocation.objects.filter(active=True).exists())
        self.assertEqual(list(campaign_controls(self.campaign, keys=["0" * 64])), [])

    def test_interrupted_cascade_rolls_back_rekeying_and_can_be_retried(self):
        source = self.source(party="", label="")
        original_key = source.control_key
        entry = self.entry(party="NA", label="")
        initialize_controls(self.campaign)
        originals = list(self.campaign.global_controls.order_by("key").values("key", "data", "current_data"))
        with patch("reconciliation.global_control.campaign_controls", side_effect=RuntimeError("Interruption")):
            with self.assertRaisesRegex(RuntimeError, "Interruption"):
                apply_odg_cascade(self.campaign)
        source.refresh_from_db()
        entry.refresh_from_db()
        self.campaign.refresh_from_db()
        self.assertEqual(source.control_key, original_key)
        self.assertEqual(entry.control_key, entry.data["control_key"])
        self.assertNotIn("odg_policy", self.campaign.metadata)
        self.assertEqual(list(self.campaign.global_controls.order_by("key").values("key", "data", "current_data")), originals)
        self.assertEqual(apply_odg_cascade(self.campaign)["matched"], 1)

    def test_collective_three_rules_cadrage_dashboard_and_ods_unchanged(self):
        a = self.source()
        self.entry("1", "70", party="NAFOO")
        self.entry("2", "30", party="NAFOO")
        self.source("B", "50", "ODG002", label="Autre")
        self.entry("1", "50", "ODG002", label="Différent")
        self.source("C", "30", "ODG003", label="Encore")
        self.entry("1", "30", "ODG003", party="BAR", label="Différent")
        ods = self.source("ODS", "12", "ODS001", party="ODS_ONLY", label="ODS")
        self.entry("1", "12", "ODS001", party="ODS_ONLY", label="ODS")
        initialize_controls(self.campaign)
        before = self.campaign.global_controls.get(key=ods.control_key).data
        result = apply_odg_cascade(self.campaign)
        self.assertEqual(result["rules"], {"ODG_R1": 1, "ODG_R2": 1, "ODG_R3": 1})
        self.assertEqual(apply_odg_cascade(self.campaign), result)
        a.refresh_from_db()
        self.assertEqual(a.data["sage_third_party_code"], "FOO")
        auto = self.campaign.global_controls.get(key=a.control_key)
        self.assertTrue(auto.data["auto_validated"])
        self.assertEqual(auto.data["sage_count"], 2)
        self.assertEqual(self.campaign.global_controls.get(key=ods.control_key).data, before)
        self.assertEqual(self.campaign.global_controls.get(key=ods.control_key).current_data, None)
        self.assertFalse(LineReview.objects.exists())
        self.assertFalse(ManualAllocation.objects.exists())
        accounting = refresh_project(self.campaign, "P")
        self.assertEqual(accounting.atlas, Decimal("192"))
        self.assertEqual(accounting.sage, Decimal("192"))
        self.assertEqual(accounting.data["counts"]["odg_auto_lines"], 3)
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard:index"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["odg_matched"], 3)
        response = self.client.get(reverse("reconciliation:reviews"), {"view": "controls"})
        self.assertEqual(response.status_code, 200)

    def test_correction_releases_whole_group_and_retains_initial_audit(self):
        a = self.source()
        e = self.entry()
        self.activate()
        a.refresh_from_db()
        original = self.campaign.global_controls.get(key=a.control_key)
        corrected = correct_inventory(a.pk, self.user, reason="AMOUNT", amount="90", expected_version=0)
        self.assertNotEqual(corrected.control_key, original.key)
        e.refresh_from_db()
        self.assertEqual(e.control_key, e.data["control_key"])
        original.refresh_from_db()
        self.assertTrue(original.data["auto_validated"])
        self.assertFalse(original.current_data["auto_validated"])
        self.assertTrue(original.current_data["odg_released"])
        self.assertEqual(refresh_project(self.campaign, "P").atlas, Decimal("90"))

    def test_manual_replacement_is_explicit_and_no_double_assignment(self):
        a = self.source()
        e = self.entry()
        self.activate()
        with self.assertRaises(ValidationError):
            confirm_inventory_link(a.pk, self.user, entry_ids=[e.pk], comment="Contrôle humain", expected_version=0)
        linked = confirm_inventory_link(a.pk, self.user, entry_ids=[e.pk], comment="Contrôle humain",
                                       expected_version=0, replace_existing=True)
        self.assertEqual(linked.inventory_match.actor, self.user)
        b = self.source("B")
        with self.assertRaises(ValidationError):
            confirm_inventory_link(b.pk, self.user, entry_ids=[e.pk], comment="Concurrence", expected_version=0)
        self.assertEqual(ManualAllocation.objects.filter(active=True).count(), 1)

    def test_preexisting_correction_and_manual_link_keep_priority(self):
        a = self.source()
        e = self.entry()
        initialize_controls(self.campaign)
        linked = confirm_inventory_link(a.pk, self.user, entry_ids=[e.pk], comment="Antérieur", expected_version=0)
        result = apply_odg_cascade(self.campaign)
        self.assertEqual(result["matched"], 0)
        self.assertEqual(result["protected"], 1)
        self.assertEqual(linked.inventory_match.actor, self.user)
        self.assertEqual(ManualAllocation.objects.filter(active=True).count(), 1)

    def test_real_import_then_manual_link_carried_before_next_odg_activation(self):
        from reconciliation_contract.atlas_context import ATLAS_CONTEXT
        from .campaigns import normalize_inventory
        from .review_import import import_bundle
        from imports_app.services import build_business_key

        raw = {"Code projet": "P", "Année": 2026, "Id": "ODG_IMPORT", "Statut BAP": "Comptabilisé",
               "Total charges projet (€)": "100", "Total charges SAGE (€)": "100", "N° pièce SAGE": "ODG001",
               "Date comptable": "2026-01-01", "Code tiers SAGE": "FOO", "Libellé ATLAS": "",
               "Libellé SAGE": "Mission été", "Devise": "EUR"}
        data = normalize_inventory(raw, extended=True)
        source = self.source("ODG_IMPORT")
        source.data = data
        source.business_key = build_business_key("P", "ODG_IMPORT", 2026)
        source.save(update_fields=["data", "business_key"])
        entry = self.entry()
        self.activate()
        confirm_inventory_link(source.pk, self.user, entry_ids=[entry.pk], comment="Décision à conserver",
                               expected_version=0, replace_existing=True)
        initial_link = ManualAllocation.objects.get(active=True).link
        comparable = {k: v for k, v in data.items() if k not in ATLAS_CONTEXT.values()}
        with party_scope(True):
            control = snapshot(control_identity(comparable), [comparable], [entry.data["entry"]],
                               amount_field="total_sage_charges", tolerance="0.01")
        header = {"type": "campaign", "schema_version": 3, "name": "ODG importée", "year": 2026,
                  "scope": "test", "controls_available": True, "sage_amount_currency": "EUR",
                  "amount_field": "total_sage_charges", "tolerance": "0.01", "capabilities": [CAPABILITY],
                  "sage_exclusions": exclusion_policy(), "ods_party_policy": "missing-equivalent-v1"}
        from reconciliation_contract.odg_plan import CAPABILITY as PLAN_CAPABILITY, build_plan
        header.update(capabilities=[CAPABILITY, PLAN_CAPABILITY], odg_plan_version=1, odg_matching_policy=POLICY)
        plan = build_plan("P", [data], [entry.data], ["FOO"])
        rows = [header, {"type": "inventory", "atlas": raw}, {"type": "sage_inventory", "data": entry.data},
                {"type": "odg_plan", "data": plan},
                {"type": "control", "data": control}]
        content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        footer = {"complete": 0, "inventory_count": 1, "control_count": 1, "sage_inventory_count": 1, "odg_plan_count": 1,
                  "control_statuses": {control["status"]: 1}, "stream_sha256": hashlib.sha256(content.encode()).hexdigest()}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "odg.jsonl"
            path.write_text(content + json.dumps(footer) + "\n", encoding="utf-8")
            import_bundle(path)
        current = Campaign.objects.get(is_current=True)
        carried = current.inventory.get(source_id="ODG_IMPORT")
        self.assertEqual(current.metadata["odg_summary"]["protected"], 1)
        self.assertEqual(current.metadata["odg_summary"]["matched"], 0)
        self.assertEqual(carried.inventory_match.comment, "Décision à conserver")
        self.assertEqual(carried.inventory_match.actor, self.user)
        self.assertTrue(carried.business_events.filter(kind="CARRY").exists())
        initial_link.refresh_from_db()
        self.assertTrue(initial_link.active)

    def test_missing_party_key_restored_on_correction_and_ui_allows_replacement(self):
        a = self.source(party="")
        self.entry(party="NA")
        self.activate()
        self.client.force_login(self.user)
        response = self.client.get(reverse("reconciliation:inventory-detail", args=[a.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["requires_replace"])
        original_key = a.control_key
        corrected = correct_inventory(a.pk, self.user, reason="AMOUNT", amount="90", expected_version=0)
        self.assertEqual(corrected.control_key, original_key)

    def test_one_cent_group_tolerance_does_not_hide_project_gap(self):
        a = self.source(amount="100.01")
        self.entry(amount="100")
        self.activate()
        a.refresh_from_db()
        accounting = refresh_project(self.campaign, "P")
        self.assertEqual(self.campaign.accounting_groups.get(control__key=a.control_key).state, "CADRE")
        self.assertEqual(accounting.gap, Decimal("0.01"))
        self.assertEqual(accounting.state, "NON_CADRE")

    def test_closed_campaign_and_shared_ods_key_are_not_rewritten(self):
        self.source()
        self.entry()
        self.source("ODS", "10", "ODS001")
        self.entry("1", "10", "ODS001")
        self.assertEqual(self.activate()["matched"], 0)
        self.campaign.is_current = False
        self.campaign.save(update_fields=["is_current"])
        with self.assertRaises(ValidationError):
            apply_odg_cascade(self.campaign)
