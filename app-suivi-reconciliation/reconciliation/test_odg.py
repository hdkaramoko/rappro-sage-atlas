"""Intégration courte SQLite/PostgreSQL, corrections, cadrage et priorité humaine."""

from decimal import Decimal
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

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
from .business import confirm_inventory_link, correct_inventory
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
        rows = [header, {"type": "inventory", "atlas": raw}, {"type": "sage_inventory", "data": entry.data},
                {"type": "control", "data": control}]
        content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        footer = {"complete": 0, "inventory_count": 1, "control_count": 1, "sage_inventory_count": 1,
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
