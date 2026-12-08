"""Recette du nouveau contrat : import réel, reports, rejeu et rollback."""

import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from accounts.models import User
from reconciliation_contract import digest
from .business import confirm_inventory_link, correct_inventory
from .models import Campaign, CampaignOdgPlan, LineReview
from .review_import import import_bundle


class OdgPlanTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.folder = TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.root = Path(cls.folder.name)
        repo = Path(__file__).resolve().parents[2]
        cls.fixtures = {}
        for automatic in (False, True, "shared", "ambiguous"):
            flags = ["--automatic"] if automatic is True else ["--" + automatic] if isinstance(automatic, str) else []
            python = repo / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            run = subprocess.run([str(python), "-m", "examples.odg_plan_fixture",
                                  str(cls.root), *flags], cwd=repo,
                                 capture_output=True, text=True, timeout=60)
            if run.returncode:
                raise RuntimeError(run.stdout + run.stderr)
            cls.fixtures[automatic] = [json.loads(v) for v in (cls.root / "odg-plan.jsonl").read_text(encoding="utf-8").splitlines()]

    def write(self, records):
        content = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records[:-1])
        records[-1]["stream_sha256"] = hashlib.sha256(content.encode()).hexdigest()
        path = self.root / "import.jsonl"
        path.write_text(content + json.dumps(records[-1]) + "\n", encoding="utf-8")
        return path

    def load(self, *, automatic=False, shared=False, ambiguous=False):
        records = copy.deepcopy(self.fixtures["ambiguous" if ambiguous else "shared" if shared else automatic])
        records[0]["name"] = f"Campagne {Campaign.objects.count()}"
        import_bundle(self.write(records))
        return Campaign.objects.get(is_current=True)

    def test_nominal_reuses_export_without_matching_or_provisional_odg_controls(self):
        with patch("reconciliation.odg.match_odg", side_effect=AssertionError("Rejeu inattendu")):
            c = self.load()
        self.assertEqual(c.metadata["odg_summary"]["exported_projects"], 1)
        self.assertEqual(c.metadata["odg_summary"]["replayed_projects"], [])
        self.assertFalse(c.global_controls.filter(odg_retired=True).exists())
        self.assertEqual(c.global_controls.filter(data__odg__rule="ODG_R1").count(), 1)
        counts = (c.inventory.count(), c.global_controls.count(), CampaignOdgPlan.objects.count())
        import_bundle(self.root / "import.jsonl")
        self.assertEqual(Campaign.objects.count(), 1)
        self.assertEqual(counts, (c.inventory.count(), c.global_controls.count(), CampaignOdgPlan.objects.count()))

    def test_completed_initialization_does_not_requalify_existing_controls(self):
        c = self.load()
        from .global_control import initialize_controls
        before = list(c.global_controls.order_by("key").values("key", "data", "current_data", "current_version"))
        with patch("reconciliation.business_calculation.business_inputs", side_effect=AssertionError("Contrôle existant recalculé")):
            initialize_controls(c)
        self.assertEqual(before, list(c.global_controls.order_by("key").values("key", "data", "current_data", "current_version")))

    def test_two_campaigns_preserve_manual_link_and_replay_r2(self):
        first = self.load()
        user = User.objects.create_user("odg-plan-admin", is_staff=True)
        h = first.inventory.get(source_id="H")
        s1 = first.sage_inventory.get(document="ODG009")
        try:
            confirm_inventory_link(h.pk, user, entry_ids=[s1.pk], comment="S1 réservée", expected_version=0, replace_existing=True)
        except ValidationError as exc:
            from .global_control import campaign_controls
            self.fail(str(exc) + json.dumps(list(campaign_controls(first)), ensure_ascii=False))
        second = self.load()
        self.assertEqual(second.metadata["odg_summary"]["replayed_projects"], ["P"])
        a = second.inventory.get(source_id="A")
        group = second.global_controls.get(key=a.control_key).data["odg"]
        self.assertEqual(group["rule"], "ODG_R2")
        self.assertEqual(group["sage_refs"], [second.sage_inventory.get(document="ODG001").entry_ref])
        self.assertEqual(second.inventory.get(source_id="H").inventory_match.comment, "S1 réservée")
        self.assertTrue(second.inventory.get(source_id="H").business_events.filter(kind="CARRY").exists())

    def test_first_campaign_accounts_for_post_validation_reservation(self):
        # Le validateur actuel refuse les affectations Envoyé vers les clés ODG.
        # Injection explicite à sa frontière pour tester la réservation, sans
        # élargir les règles métier de validation existantes.
        from .models import ControlContribution
        def reserve(campaign, **kwargs):
            line = LineReview.objects.get(campaign=campaign)
            entry = campaign.sage_inventory.get(document="ODG009")
            control = campaign.controls.get(key=entry.control_key)
            ControlContribution.objects.create(control=control, line=line, amount=100, entries=[entry.entry_ref])
        with patch("reconciliation.auto_validation.apply_automatic_validations", side_effect=reserve):
            c = self.load(automatic=True)
        self.assertEqual(c.metadata["odg_summary"]["replayed_projects"], ["P"])
        a = c.inventory.get(source_id="A")
        self.assertEqual(c.global_controls.get(key=a.control_key).data["odg"]["rule"], "ODG_R2")

    def test_existing_automatic_validation_does_not_expand_odg_rules(self):
        c = self.load(automatic=True)
        self.assertEqual(LineReview.objects.get().state, "DRAFT")
        self.assertIn("non résolue", " ".join(c.reviews.get().reasons))
        self.assertEqual(c.metadata["odg_summary"]["replayed_projects"], [])

    def test_shared_ods_odg_source_key_is_protected_at_export_and_import(self):
        with patch("reconciliation.odg.match_odg", side_effect=AssertionError("Rejeu inattendu")):
            c = self.load(shared=True)
        self.assertEqual(c.metadata["odg_summary"]["protected"], 1)
        self.assertEqual(c.metadata["odg_summary"]["groups"], 0)
        self.assertEqual(c.inventory.get(source_id="A").control_key, c.inventory.get(source_id="H").control_key)
        self.assertFalse(c.global_controls.filter(data__odg__isnull=False).exists())

    def test_reserving_unmatched_competitor_changes_uniqueness(self):
        first = self.load(ambiguous=True)
        self.assertEqual(first.metadata["odg_summary"]["groups"], 0)
        user = User.objects.create_user("uniqueness-admin", is_staff=True)
        h = first.inventory.get(source_id="H")
        s1 = first.sage_inventory.get(document="ODG009")
        confirm_inventory_link(h.pk, user, entry_ids=[s1.pk], comment="Concurrent réservé", expected_version=0, replace_existing=True)
        second = self.load(ambiguous=True)
        self.assertEqual(second.metadata["odg_summary"]["replayed_projects"], ["P"])
        self.assertEqual(second.metadata["odg_summary"]["matched"], 1)
        a = second.inventory.get(source_id="A")
        group = second.global_controls.get(key=a.control_key).data["odg"]
        self.assertEqual(group["sage_refs"], [second.sage_inventory.get(document="ODG001").entry_ref])

    def test_revision_and_correction_carry_remain_available(self):
        first = self.load()
        user = User.objects.create_user("corrector", is_staff=True)
        a = first.inventory.get(source_id="A")
        original = a.control_key
        correct_inventory(a.pk, user, reason="AMOUNT", amount="90", comment="Correction", expected_version=0)
        a.refresh_from_db()
        self.assertNotEqual(a.control_key, original)
        second = self.load()
        a = second.inventory.get(source_id="A")
        self.assertEqual(str(a.adjustment.amount), "90.00")
        self.assertEqual(second.metadata["odg_summary"]["protected"], 1)

    def test_old_contract_missing_plan_and_corruption_fail_atomically(self):
        for variant in ("old", "missing", "invalid"):
            records = copy.deepcopy(self.fixtures[False])
            if variant == "old":
                records[0]["capabilities"] = ["sage_inventory_v1"]
            elif variant == "missing":
                records = [r for r in records if r.get("type") != "odg_plan"]
                records[-1]["odg_plan_count"] = 0
            else:
                plan = next(r["data"] for r in records if r.get("type") == "odg_plan")
                plan["result"]["matches"][0]["sage_refs"] = ["ABSENT"]
                plan["signature"] = digest({k: v for k, v in plan.items() if k != "signature"})
            with self.assertRaises(ValidationError):
                import_bundle(self.write(records))
            self.assertFalse(Campaign.objects.exists())
            self.assertFalse(CampaignOdgPlan.objects.exists())

    def test_interruption_rolls_back_then_retry_succeeds(self):
        with patch("reconciliation.accounting.prepare_campaign", side_effect=RuntimeError("Interruption")):
            with self.assertRaisesRegex(RuntimeError, "Interruption"):
                self.load()
        self.assertFalse(Campaign.objects.exists())
        self.assertFalse(CampaignOdgPlan.objects.exists())
        self.assertEqual(self.load().metadata["odg_summary"]["matched"], 1)

    def test_worker_staging_resumes_after_plan_without_duplicate(self):
        from uuid import uuid4
        from imports_app.jobs import worker_lock
        from imports_app.models import MatchingJob
        from imports_app.resumable import staged_postgres_import, verify_source
        records = copy.deepcopy(self.fixtures[False])
        path = self.write(records)
        job = MatchingJob.objects.create(bundle_name="odg.jsonl", state="QUEUED", generation=uuid4(),
            file_hash=hashlib.sha256(path.read_bytes()).hexdigest(), source_size=path.stat().st_size)
        def interrupt(phase, *args, **kwargs):
            if phase == "Préparation : odg_plan":
                raise RuntimeError("Arrêt après plan")
        with override_settings(MATCHING_JOB_ROOT=self.root, MATCHING_IMPORT_BATCH_SIZE=1), worker_lock():
            header, *_ = verify_source(path, job)
            with self.assertRaisesRegex(RuntimeError, "Arrêt après plan"):
                staged_postgres_import(path, job, header, interrupt)
            self.assertFalse(Campaign.objects.exists())
            self.assertEqual(CampaignOdgPlan.objects.count(), 1)
            job.refresh_from_db()
            staged_postgres_import(path, job, header, lambda *a, **k: None)
        job.refresh_from_db()
        self.assertEqual(job.state, "SUCCESS")
        self.assertEqual(CampaignOdgPlan.objects.count(), 1)
        self.assertEqual(Campaign.objects.get().metadata["odg_summary"]["matched"], 1)
