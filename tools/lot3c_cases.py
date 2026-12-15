"""Deux scénarios regroupés : vrai nettoyage partiel, reprise, refus et restauration."""

import copy
import io
import json
import os
import secrets
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

import psycopg
from accounts.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook
from projects.models import Project, ProjectPortfolio
from reconciliation.business import correct_inventory
from reconciliation.models import (
    Campaign,
    CampaignAction,
    CampaignInventory,
    HistoryEvidence,
    HistorySource,
    ReviewEvent,
)
from reconciliation.review_import import import_bundle
from reconciliation.test_campaigns import CampaignTests, atlas, proposal
from reconciliation.test_sage_inventory import sign_records

from tools.lot2_cases import business_state, emit


def modern():
    return find_spec("reconciliation.retention_writer") is not None


class Fixture(TransactionTestCase):
    bundle = CampaignTests.bundle

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.user = User.objects.create_superuser(
            "operateur", password="synthetic-only"
        )
        self.project = Project.objects.create(code="P", label="Synthétique")
        Project.objects.create(code="Q", label="Second projet synthétique")
        ProjectPortfolio.objects.create(user=self.user, project=self.project)
        rows = [
            atlas(
                name,
                **{
                    "Code tiers SAGE": "T",
                    "Statut BAP": "Envoyé SAGE" if name == "A" else "Comptabilisé",
                    "Total charges SAGE (€)": None if name == "A" else "100",
                    "N° pièce SAGE": "" if name == "A" else name,
                },
            )
            for name in ("A", "Z", "B", "C")
        ]
        proposals = [
            proposal(
                [row],
                key="individual-" + row["Id"],
                project="Q" if row["Id"] == "C" else "P",
                evidence=[
                    {
                        "id": "S" + row["Id"],
                        "rows": [
                            {
                                "Numéro pièce": row["Id"],
                                "Date comptable": "2026-01-01",
                                "Projet": "Q" if row["Id"] == "C" else "P",
                                "Journal": "ACH",
                                "N° de ligne comptable": str(n + 1),
                                "N° de ligne Analytique": "1",
                                "Code Tiers - Tiers doc Orig": "T",
                                "Libellé pièce": "Mission",
                                "Devise": "EUR",
                                "Charges (Dépenses)": "100",
                            }
                        ],
                    }
                ],
                auto_validation={
                    "source": "AUTO",
                    "rule": "MATCH_AMOUNT",
                    "state": "VALIDATED",
                },
            )
            for n, row in enumerate(rows)
        ]
        next(row for row in rows if row["Id"] == "C")["Code projet"] = "Q"
        path = self.bundle(inventory=rows, proposals=proposals)
        records = [
            json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
        ]
        self.records = [
            r
            for r in records
            if r.get("type") != "proposal" or r["key"] == "individual-A"
        ]
        self.records[-1]["complete"] = 1
        self.old = self.load(self.records, "N")
        zero = self.old.inventory.get(source_id="Z")
        correct_inventory(
            zero.pk,
            self.user,
            reason="AMOUNT",
            amount="0.00",
            comment="Zéro justifié",
            expected_version=zero.business_version,
        )
        self.event = CampaignAction.objects.filter(
            inventory=zero, kind="CORRECTION"
        ).get()
        second = [
            r
            for r in copy.deepcopy(self.records)
            if not (r.get("type") == "inventory" and r["atlas"]["Id"] == "B")
        ]
        next(
            r
            for r in second
            if r.get("type") == "inventory" and r["atlas"]["Id"] == "C"
        )["atlas"]["Total charges projet (€)"] = "101"
        self.current = self.load(second, "N+1")
        self.assertEqual(self.current.inventory.get(source_id="C").change, "CHANGED")
        self.assertFalse(self.current.inventory.get(source_id="B").present)
        self.old_counts = [self.old.inventory.count(), self.old.sage_inventory.count()]
        self.client.force_login(self.user)

    def load(self, records, name):
        records = copy.deepcopy(records)
        records[0]["name"] = name
        records[-1]["inventory_count"] = sum(
            r.get("type") == "inventory" for r in records
        )
        from collections import Counter

        from reconciliation.campaigns import normalize_inventory

        from reconciliation_contract import control_identity, snapshot
        from reconciliation_contract.atlas_context import ATLAS_CONTEXT

        accounted = [
            normalize_inventory(r["atlas"], extended=True)
            for r in records
            if r.get("type") == "inventory"
            and r["atlas"]["Statut BAP"] == "Comptabilisé"
        ]
        accounted = [
            {k: v for k, v in row.items() if k not in ATLAS_CONTEXT.values()}
            for row in accounted
        ]
        for record in records:
            if record.get("type") == "control":
                original = record["data"]
                record["data"] = snapshot(
                    original["identity"],
                    [
                        a
                        for a in accounted
                        if control_identity(a) == original["identity"]
                    ],
                    original["entries"],
                    amount_field=original["amount_field"],
                    tolerance=original["tolerance"],
                )
        records[-1]["control_statuses"] = dict(
            Counter(r["data"]["status"] for r in records if r.get("type") == "control")
        )
        sign_records(records)
        path = Path(self.folder.name) / "campaign.jsonl"
        path.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in records),
            encoding="utf-8",
        )
        import_bundle(path)
        return Campaign.objects.get(is_current=True)

    def plan(self):
        from reconciliation.retention_service import read_report

        return read_report(selected=self.old.pk)["plan"]

    def apply(self, plan, receipt, **kwargs):
        output = io.StringIO()
        call_command(
            "reduce_campaign_inventory",
            campaign=self.old.pk,
            apply=True,
            expected_plan=plan["plan_sha256"],
            backup_manifest=str(receipt),
            operator_id=self.user.pk,
            stdout=output,
            **kwargs,
        )
        return json.loads(output.getvalue())

    def maintain(self, state="ACTIVE"):
        from maintenance.models import MaintenanceState

        MaintenanceState.objects.update_or_create(pk=1, defaults={"state": state})

    def external_backup(self, plan, key, *, again=False):
        folder = Path(os.environ["LOT1BIS_ARTIFACTS"]) / "backup"
        plan_file = Path(self.folder.name) / "plan.json"
        plan_file.write_text(json.dumps(plan), encoding="utf-8")
        env = {**os.environ, "IMPORT_TEST_DB": "test_lot1_import_test"}
        command = [
            sys.executable,
            "-m",
            "tools.lot3c_backup",
            "--plan",
            str(plan_file),
            "--folder",
            str(folder),
            "--key-file",
            str(key),
        ]
        if again:
            command.append("--restore-again")
        result = subprocess.run(
            command, env=env, capture_output=True, text=True, timeout=90, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return folder / "receipt.json"

    def workbook(self):
        result = self.client.get(
            reverse("reconciliation:campaign-export", args=[self.old.pk])
        )
        self.assertEqual(result.status_code, 200)
        book = load_workbook(io.BytesIO(result.content), read_only=True, data_only=True)
        rows = {sheet.title: list(sheet.values) for sheet in book}
        book.close()
        return rows


class ReductionJourney(Fixture):
    def test_committed_reduction_history_n2_restore(self):
        before_export = self.workbook()
        before_events = list(CampaignAction.objects.order_by("pk").values())
        before_proofs = list(HistoryEvidence.objects.order_by("pk").values())
        before_sources = list(HistorySource.objects.order_by("pk").values())
        before_business = business_state()
        removed = [0, 0]
        if modern():
            self.maintain()
            with tempfile.TemporaryDirectory(prefix="retention-trust-") as trust:
                key = Path(trust) / "verifier.key"
                key.write_bytes(secrets.token_bytes(32))
                with override_settings(
                    CAMPAIGN_RETENTION_ENVIRONMENT_ID="lot3c-disposable",
                    CAMPAIGN_RETENTION_REDUCTION_ENABLED=True,
                    CAMPAIGN_RETENTION_RECEIPT_KEY_FILE=str(key),
                ):
                    plan = self.plan()
                    self.assertTrue(plan["writer_ready"], plan["write_blockers"])
                    self.assertGreater(plan["candidate_rows"], 0)
                    receipt = self.external_backup(plan, key)
                    with (
                        override_settings(CAMPAIGN_RETENTION_REDUCTION_ENABLED=False),
                        self.assertRaises(CommandError),
                    ):
                        self.apply(plan, receipt)
                    for changes in (
                        {"operator_id": self.user.pk + 10000},
                        {"expected_plan": "0" * 64},
                        {"backup_manifest": str(receipt) + ".absent"},
                    ):
                        arguments = {
                            "campaign": self.old.pk,
                            "apply": True,
                            "expected_plan": plan["plan_sha256"],
                            "backup_manifest": str(receipt),
                            "operator_id": self.user.pk,
                            "stdout": io.StringIO(),
                            **changes,
                        }
                        with self.assertRaises(CommandError):
                            call_command("reduce_campaign_inventory", **arguments)
                    altered = Path(trust) / "altered.json"
                    raw = json.loads(receipt.read_text(encoding="utf-8"))
                    raw["body"]["source_target_sha256"] = "0" * 64
                    altered.write_text(json.dumps(raw), encoding="utf-8")
                    with self.assertRaises(CommandError):
                        self.apply(plan, altered)
                    self.assertEqual(
                        self.old_counts,
                        [self.old.inventory.count(), self.old.sage_inventory.count()],
                    )
                    interrupted = self.apply(plan, receipt, batch_size=1, max_batches=1)
                    self.assertEqual(interrupted["state"], "RUNNING")
                    self.assertEqual(
                        self.client.get(
                            reverse("reconciliation:campaign", args=[self.old.pk])
                        ).status_code,
                        503,
                    )
                    with (
                        psycopg.connect(
                            host="127.0.0.1",
                            port=55443,
                            dbname="test_lot1_import_test",
                            user="lot1_import_test",
                            password="disposable_local_only",
                            autocommit=True,
                        ) as newcomer,
                        self.assertRaises(psycopg.errors.LockNotAvailable),
                    ):
                        newcomer.execute(
                            "UPDATE accounts_user SET last_name='interdit' WHERE id=%s",
                            [self.user.pk],
                        )
                    env = {
                        **os.environ,
                        "IMPORT_TEST_DB": "test_lot1_import_test",
                        "CAMPAIGN_RETENTION_REDUCTION_ENABLED": "1",
                        "CAMPAIGN_RETENTION_ENVIRONMENT_ID": "lot3c-disposable",
                        "CAMPAIGN_RETENTION_RECEIPT_KEY_FILE": str(key),
                    }
                    resumed = subprocess.run(
                        [
                            sys.executable,
                            "manage.py",
                            "reduce_campaign_inventory",
                            "--campaign",
                            str(self.old.pk),
                            "--apply",
                            "--resume",
                            "--batch-size",
                            "1",
                            "--expected-plan",
                            plan["plan_sha256"],
                            "--backup-manifest",
                            str(receipt),
                            "--operator-id",
                            str(self.user.pk),
                        ],
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=60,
                        check=False,
                    )
                    self.assertEqual(
                        resumed.returncode, 0, resumed.stdout + resumed.stderr
                    )
                    finished = json.loads(resumed.stdout)
                    self.assertEqual(finished["state"], "DONE")
                    self.assertTrue(self.apply(plan, receipt)["already_completed"])
                    with psycopg.connect(
                        host="127.0.0.1",
                        port=55443,
                        dbname="test_lot1_import_test",
                        user="lot1_import_test",
                        password="disposable_local_only",
                    ) as fresh:
                        counts = [
                            fresh.execute(
                                "SELECT count(*) FROM "
                                + table
                                + " WHERE campaign_id=%s",
                                [self.old.pk],
                            ).fetchone()[0]
                            for table in (
                                "reconciliation_campaigninventory",
                                "reconciliation_campaignsageentry",
                            )
                        ]
                    removed = [
                        old - new
                        for old, new in zip(self.old_counts, counts, strict=True)
                    ]
                    self.assertTrue(all(n > 0 for n in removed), removed)
                    self.assertFalse(
                        CampaignInventory.objects.filter(
                            campaign=self.old, source_id__in=["B", "C"]
                        ).exists()
                    )
                    self.assertEqual(
                        list(CampaignAction.objects.order_by("pk").values()),
                        before_events,
                    )
                    self.assertEqual(
                        list(HistoryEvidence.objects.order_by("pk").values()),
                        before_proofs,
                    )
                    self.assertEqual(
                        list(HistorySource.objects.order_by("pk").values()),
                        before_sources,
                    )
                    self.assertEqual(before_business, business_state())
                    self.external_backup(plan, key, again=True)
            self.maintain("NORMAL")
            gone = next(
                s
                for s in plan["exact_deletion_scope"]
                if s["table"] == "reconciliation_campaigninventory"
            )["identities"][0]["pk"]
            self.assertEqual(
                self.client.get(
                    reverse("reconciliation:inventory-detail", args=[gone])
                ).status_code,
                410,
            )
            control = self.old.global_controls.first()
            self.assertEqual(
                self.client.get(
                    reverse("reconciliation:global-control-detail", args=[control.pk])
                ).status_code,
                410,
            )
            self.assertEqual(
                self.client.get(
                    reverse("reconciliation:campaign", args=[self.old.pk]),
                    {"tab": "inventory"},
                ).status_code,
                410,
            )
            self.assertEqual(
                self.client.get(
                    reverse("reconciliation:database-export"), {"campaign": self.old.pk}
                ).status_code,
                409,
            )
            current_export = self.client.get(
                reverse("reconciliation:database-export"), {"campaign": self.current.pk}
            )
            self.assertEqual(current_export.status_code, 200)
            body = json.loads(b"".join(current_export.streaming_content))
            self.assertEqual(
                len(body["tables"]["reconciliation.campaigninventory"]),
                self.current.inventory.count(),
            )
            current_export.close()
        history = self.client.get(
            reverse("reconciliation:history-event", args=["action", self.event.pk])
        )
        self.assertContains(history, "Zéro justifié")
        self.assertEqual(self.workbook(), before_export)
        self.assertEqual(
            self.client.get(
                reverse("reconciliation:campaign", args=[self.old.pk])
            ).status_code,
            200,
        )
        self.user.is_superuser = self.user.is_staff = False
        self.user.save(update_fields=["is_superuser", "is_staff"])
        ProjectPortfolio.objects.filter(user=self.user).delete()
        self.assertEqual(
            self.client.get(
                reverse("reconciliation:history-event", args=["action", self.event.pk])
            ).status_code,
            404,
        )
        ProjectPortfolio.objects.create(user=self.user, project=self.project)
        third = copy.deepcopy(self.records)
        next(
            r for r in third if r.get("type") == "inventory" and r["atlas"]["Id"] == "C"
        )["atlas"]["Total charges projet (€)"] = "102"
        with patch(
            "django.utils.timezone.now",
            return_value=datetime(2026, 12, 14, 14, tzinfo=UTC),
        ):
            final = self.load(third, "N+2")
        self.assertEqual(final.inventory.get(source_id="B").change, "RETURNED")
        self.assertEqual(final.inventory.get(source_id="C").change, "CHANGED")
        self.assertEqual(final.previous_id, self.current.pk)
        emit(
            "journey",
            {
                "business": business_state(),
                "export": before_export,
                "events": [
                    {k: v for k, v in row.items() if k != "request_id"}
                    for row in CampaignAction.objects.order_by("pk").values()
                ],
                "review_events": list(ReviewEvent.objects.order_by("pk").values()),
                "current_inventory": list(final.inventory.order_by("pk").values()),
                "old_counts": self.old_counts,
                "removed": removed,
            },
        )


class ReductionSafety(Fixture):
    def test_refusals_and_exclusion(self):
        from imports_app.models import MatchingJob
        from reconciliation.retention_gate import PUBLICATION_KEY, exclusive
        from reconciliation.retention_receipt import verify_receipt

        before = business_state()
        output = io.StringIO()
        with self.assertRaises(CommandError):
            call_command(
                "reduce_campaign_inventory",
                campaign=self.old.pk,
                apply=True,
                stdout=output,
            )
        self.assertEqual(before, business_state())
        with override_settings(CAMPAIGN_RETENTION_ENVIRONMENT_ID="lot3c-disposable"):
            self.assertFalse(self.plan()["writer_ready"])
            self.maintain()
            plan = self.plan()
            self.assertEqual(plan["plan_sha256"], self.plan()["plan_sha256"])
            job = MatchingJob.objects.create(
                state="RETRYABLE",
                active=False,
                atlas_name="synthetic",
                sage_name="synthetic",
            )
            self.assertFalse(self.plan()["writer_ready"])
            job.state = "ABANDONED"
            with (
                override_settings(CAMPAIGN_RETENTION_REDUCTION_ENABLED=True),
                self.assertRaisesMessage(CommandError, "Plan périmé"),
            ):
                self.apply(plan, "attestation-non-lue-plan-perime.json")
            job.save(update_fields=["state"])
            self.assertNotEqual(plan["plan_sha256"], self.plan()["plan_sha256"])
            from django.db import models
            from reconciliation.models import HistoryCoverage

            source = HistorySource.objects.filter(campaign=self.old).first()
            proof_key = source.payload["inventory"]["data_ref"]
            proof = HistoryEvidence.objects.get(pk=proof_key)
            raw_proofs = models.QuerySet(model=HistoryEvidence, using=connection.alias)
            raw_proofs.filter(pk=proof_key).update(payload={})
            try:
                self.assertTrue(HistoryCoverage.objects.get(campaign=self.old).complete)
                self.assertFalse(self.plan()["writer_ready"])
            finally:
                raw_proofs.filter(pk=proof_key).update(payload=proof.payload)
            self.assertTrue(self.plan()["writer_ready"])
            with psycopg.connect(
                host="127.0.0.1",
                port=55443,
                dbname="test_lot1_import_test",
                user="lot1_import_test",
                password="disposable_local_only",
                autocommit=True,
            ) as concurrent:
                concurrent.execute(
                    "SELECT pg_advisory_lock_shared(%s)", [PUBLICATION_KEY]
                )
                with self.assertRaises(BlockingIOError), exclusive():
                    pass
                concurrent.execute(
                    "SELECT pg_advisory_unlock_shared(%s)", [PUBLICATION_KEY]
                )
                with exclusive():
                    self.assertFalse(
                        concurrent.execute(
                            "SELECT pg_try_advisory_lock_shared(%s)", [PUBLICATION_KEY]
                        ).fetchone()[0]
                    )
                    with self.assertRaises(psycopg.errors.LockNotAvailable):
                        concurrent.execute(
                            "UPDATE accounts_user SET last_name='interdit' WHERE id=%s",
                            [self.user.pk],
                        )
            with tempfile.TemporaryDirectory(prefix="retention-trust-") as trust:
                key = Path(trust) / "key"
                key.write_bytes(secrets.token_bytes(32))
                fake = Path(trust) / "receipt.json"
                fake.write_text(
                    json.dumps({"body": {}, "signature": "a" * 64}), encoding="utf-8"
                )
                with (
                    override_settings(CAMPAIGN_RETENTION_RECEIPT_KEY_FILE=str(key)),
                    self.assertRaises(ValueError),
                ):
                    verify_receipt(fake, plan)
            current = Campaign.objects.get(is_current=True)
            from reconciliation.retention_service import read_report

            self.assertFalse(read_report(selected=current.pk)["plan"]["writer_ready"])
            self.old.inventory_complete = False
            self.old.save(update_fields=["inventory_complete"])
            self.assertFalse(self.plan()["writer_ready"])
        self.assertEqual(before, business_state())
        self.assertEqual(
            self.old_counts,
            [self.old.inventory.count(), self.old.sage_inventory.count()],
        )
