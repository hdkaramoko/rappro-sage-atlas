"""Recette ciblée 3B sur les seules bases PostgreSQL jetables vérifiées."""

import hashlib
import io
import json
import os
import subprocess
import tempfile
from contextlib import nullcontext
from importlib.util import find_spec
from unittest.mock import patch

from accounts.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TransactionTestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook
from projects.models import Project, ProjectPortfolio
from reconciliation.models import CampaignInventory, CampaignReview

from tools.lot2_cases import business_state, emit, no_old_inventory
from tools.lot3a_cases import SyntheticFixture


def modern():
    return find_spec("reconciliation.historical_observations") is not None


class Fixture(TransactionTestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            "operateur", password="synthetic-only"
        )
        self.project = Project.objects.create(code="P", label="Synthétique")
        ProjectPortfolio.objects.create(user=self.user, project=self.project)
        self.fixture = SyntheticFixture()
        self.addCleanup(self.fixture.close)
        self.old = self.fixture.load(4, "individual", "Ancienne")
        if hasattr(self, "before_next"):
            self.before_next()
        self.current = self.fixture.load(4, "individual", "Courante")


class HistoricalReaders(Fixture):
    def before_next(self):
        from reconciliation.business import correct_inventory
        from reconciliation.models import CampaignAction

        row = CampaignInventory.objects.filter(campaign=self.old).order_by("pk").first()
        correct_inventory(
            row.pk,
            self.user,
            reason="AMOUNT",
            amount="0.00",
            comment="Justification du zéro conservée",
            expected_version=row.business_version,
        )
        self.event = CampaignAction.objects.filter(
            inventory=row, kind="CORRECTION"
        ).get()

    def test_campaign_review_export_and_exact_source(self):
        # Le portefeuille reste la frontière, y compris après certification.
        self.user.is_superuser = False
        self.user.is_staff = False
        self.user.username = "auteur-renomme"
        self.user.save(update_fields=["is_superuser", "is_staff", "username"])
        self.client.force_login(self.user)
        expected = list(
            CampaignInventory.objects.filter(campaign=self.old)
            .order_by("pk")
            .values_list("pk", "source_id", "data", "change", "differences")
        )
        before = business_state()
        snapshot = CampaignReview.objects.filter(campaign=self.old).first()
        if modern():
            from reconciliation.historical_observations import certification

            self.assertTrue(certification(self.old)["certified"])
        with no_old_inventory([self.old.pk]) if modern() else nullcontext():
            response = self.client.get(
                reverse("reconciliation:campaign", args=[self.old.pk]),
                {"tab": "inventory", "q": "I", "project": "P"},
            )
            self.assertEqual(response.status_code, 200)
            observed = [
                (r.pk, r.source_id, r.data, r.change, r.differences)
                for r in response.context["page"]
            ]
            self.assertEqual(observed, expected)
            detail = self.client.get(
                reverse("reconciliation:campaign-review", args=[snapshot.pk])
            )
            self.assertEqual(detail.status_code, 200)
            export = self.client.get(
                reverse("reconciliation:campaign-export", args=[self.old.pk])
            )
            self.assertEqual(export.status_code, 200)
            history = self.client.get(
                reverse("reconciliation:history-event", args=["action", self.event.pk])
            )
            self.assertContains(history, "Justification du zéro conservée")
            self.assertContains(history, "operateur")
        book = load_workbook(io.BytesIO(export.content), read_only=True, data_only=True)
        cells = {sheet.title: list(sheet.values) for sheet in book}
        book.close()
        self.assertEqual(before, business_state())
        emit(
            "historical-readers",
            {
                "rows": observed,
                "workbook": cells,
                "source": snapshot.source,
                "decision": snapshot.decision,
                "business": before,
                "event_context": self.event.historical_context,
            },
        )
        ProjectPortfolio.objects.filter(user=self.user).delete()
        for name, pk in (
            ("campaign", self.old.pk),
            ("campaign-review", snapshot.pk),
            ("campaign-export", self.old.pk),
        ):
            self.assertEqual(
                self.client.get(
                    reverse("reconciliation:" + name, args=[pk])
                ).status_code,
                404,
            )


@override_settings(CAMPAIGN_RETENTION_ENVIRONMENT_ID="lot3b-disposable")
class GuardSafety(Fixture):
    def report(self):
        from reconciliation.retention_service import read_report

        return read_report(selected=self.old.pk)

    def invoke(self, **kwargs):
        output = io.StringIO()
        call_command(
            "reduce_campaign_inventory", campaign=self.old.pk, stdout=output, **kwargs
        )
        return json.loads(output.getvalue())

    def test_readonly_plans_and_refusals(self):
        before = business_state()
        first = self.report()["plan"]
        self.assertEqual(first["plan_sha256"], self.report()["plan"]["plan_sha256"])
        self.assertEqual(first["plan_sha256"], self.invoke()["plan_sha256"])
        self.assertFalse(first["writer_ready"])
        self.assertEqual(first["exact_deletion_scope"], [])
        self.assertEqual(first["candidate_rows"], 0)
        for campaign in first["campaigns"]:
            for family in campaign["families"]:
                self.assertEqual(
                    family["rows"],
                    sum(
                        family[k]
                        for k in (
                            "retained_rows",
                            "blocked_rows",
                            "indeterminate_rows",
                            "candidate_rows",
                        )
                    ),
                )
        with self.assertRaises(CommandError):
            self.invoke(apply=True)
        with self.assertRaises(CommandError):
            self.invoke(resume=True)
        with override_settings(CAMPAIGN_RETENTION_REDUCTION_ENABLED=True):
            with self.assertRaises(CommandError):
                self.invoke(apply=True)
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".json", delete=False
            ) as receipt:
                json.dump(
                    {
                        "version": 1,
                        "source_target_sha256": first["target"]["identity_sha256"],
                        "source_revision_sha256": first["data_revision_sha256"],
                        "source_plan_sha256": first["plan_sha256"],
                        "dump_sha256": "a" * 64,
                        "restored_target_sha256": "b" * 64,
                        "restore_verification_sha256": "c" * 64,
                    },
                    receipt,
                )
            try:
                for _ in range(2):
                    with self.assertRaisesMessage(
                        CommandError,
                        "verification_restauration_operationnelle_non_etablie",
                    ):
                        self.invoke(
                            apply=True,
                            expected_plan=first["plan_sha256"],
                            backup_manifest=receipt.name,
                            operator_id=self.user.pk,
                        )
            finally:
                os.unlink(receipt.name)
        self.assertEqual(
            first["data_revision_sha256"], self.report()["plan"]["data_revision_sha256"]
        )
        self.assertEqual(before, business_state())

        # PostgreSQL interdit aussi une mutation accidentelle du simulateur.
        def attempted_write(**kwargs):
            CampaignInventory.objects.update(source_id="interdit")

        with (
            patch(
                "reconciliation.management.commands.simulate_campaign_retention.simulate",
                side_effect=attempted_write,
            ),
            self.assertRaises(CommandError),
        ):
            call_command("simulate_campaign_retention", stdout=io.StringIO())
        self.assertEqual(before, business_state())
        emit("guards", {"plan": first, "removed_rows": 0})

    def test_revision_consumer_and_interruption(self):
        from imports_app.models import MatchingJob
        from reconciliation.historical_observations import certification
        from reconciliation.models import HistoryCoverage

        first = self.report()["plan"]
        job = MatchingJob.objects.create(
            state="RETRYABLE",
            active=False,
            atlas_name="synthetic",
            sage_name="synthetic",
        )
        concurrent = self.report()["plan"]
        self.assertNotEqual(first["plan_sha256"], concurrent["plan_sha256"])
        self.assertGreater(concurrent["active_or_resumable_jobs"], 0)
        job.state = "ABANDONED"
        job.save(update_fields=["state"])
        self.assertEqual(self.report()["plan"]["abandoned_jobs"], 1)
        coverage = HistoryCoverage.objects.get(campaign=self.old)
        self.assertTrue(certification(self.old)["certified"])
        from django.db import models
        from reconciliation.models import HistoryEvidence, HistorySource

        source = HistorySource.objects.filter(campaign=self.old).first()
        key = source.payload["inventory"]["data_ref"]
        proof = HistoryEvidence.objects.get(pk=key)
        raw_proofs = models.QuerySet(model=HistoryEvidence, using=connection.alias)
        # Corruption exclusivement synthétique, hors API immuable de production.
        raw_proofs.filter(pk=key).update(payload={})
        try:
            self.assertTrue(HistoryCoverage.objects.get(pk=coverage.pk).complete)
            self.assertFalse(certification(self.old)["certified"])
            self.client.force_login(self.user)
            fallback = self.client.get(
                reverse("reconciliation:campaign", args=[self.old.pk]),
                {"tab": "inventory"},
            )
            self.assertEqual(fallback.status_code, 200)
            self.assertTrue(fallback.context["historical_source_uncertified"])
            self.assertEqual(len(fallback.context["page"]), 4)
        finally:
            raw_proofs.filter(pk=key).update(payload=proof.payload)
        self.assertTrue(certification(self.old)["certified"])
        HistoryCoverage.objects.filter(pk=coverage.pk).update(observation_manifest={})
        self.assertFalse(certification(self.old)["certified"])
        self.assertNotEqual(first["plan_sha256"], self.report()["plan"]["plan_sha256"])
        with (
            override_settings(CAMPAIGN_RETENTION_REDUCTION_ENABLED=True),
            self.assertRaisesMessage(CommandError, "périmé"),
        ):
            self.invoke(
                apply=True,
                expected_plan=first["plan_sha256"],
                backup_manifest="unused.json",
                operator_id=self.user.pk,
            )
        before = self.report()["plan"]["data_revision_sha256"]
        with (
            patch(
                "reconciliation.retention_service.build_plan", side_effect=TimeoutError
            ),
            self.assertRaises(CommandError),
        ):
            self.invoke()
        self.assertEqual(before, self.report()["plan"]["data_revision_sha256"])
        # Les inventaires courants et la publication incomplète restent protégés.
        from reconciliation.retention_service import read_report

        current = read_report(selected=self.current.pk)["plan"]
        self.assertEqual(current["exact_deletion_scope"], [])
        self.current.inventory_complete = False
        self.current.save(update_fields=["inventory_complete"])
        self.assertFalse(certification(self.current)["certified"])
        self.assertFalse(self.report()["plan"]["writer_ready"])


class Restoration(Fixture):
    def test_native_backup_restore_in_another_database(self):
        import psycopg
        from psycopg import sql
        from reconciliation.retention_plan import target_identity

        from tools import lot1_import_runner as disposable

        variant = os.environ["LOT3B_VARIANT"]
        from pathlib import Path

        disposable.FOLDER = (
            Path(__file__).resolve().parents[1]
            / ".work_app/lot3b"
            / ("server-" + variant)
        )
        disposable.PORT = {"A": 55442, "B": 55443}[variant]
        state = disposable.verify()
        self.assertEqual(state["name"], os.environ["LOT3B_CONTAINER"])
        self.assertEqual(connection.settings_dict["NAME"], "test_lot1_import_test")
        dumped = subprocess.run(
            [
                "docker",
                "exec",
                state["name"],
                "pg_dump",
                "-U",
                "lot1_import_test",
                "-Fc",
                "--dbname=test_lot1_import_test",
            ],
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout
        destination = "lot3b_restore_verified"
        subprocess.run(
            [
                "docker",
                "exec",
                state["name"],
                "createdb",
                "-U",
                "lot1_import_test",
                "-T",
                "template0",
                destination,
            ],
            capture_output=True,
            check=True,
            timeout=10,
        )
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                state["name"],
                "pg_restore",
                "-U",
                "lot1_import_test",
                "--no-owner",
                "--no-acl",
                "--single-transaction",
                "--exit-on-error",
                "--dbname=" + destination,
            ],
            input=dumped,
            capture_output=True,
            check=True,
            timeout=30,
        )

        def fingerprint(db):
            tables = db.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
            ).fetchall()
            result = {}
            for (table,) in tables:
                rows = db.execute(
                    sql.SQL(
                        "SELECT to_jsonb(t)::text FROM {} t ORDER BY to_jsonb(t)::text"
                    ).format(sql.Identifier(table))
                )
                digest, count = hashlib.sha256(), 0
                for (raw,) in rows:
                    digest.update(raw.encode())
                    digest.update(b"\n")
                    count += 1
                result[table] = [count, digest.hexdigest()]
            constraints = db.execute(
                "SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid), convalidated FROM pg_constraint WHERE connamespace='public'::regnamespace ORDER BY 1,2"
            ).fetchall()
            return {"tables": result, "constraints": constraints}

        params = {
            "host": "127.0.0.1",
            "port": disposable.PORT,
            "user": "lot1_import_test",
            "password": "disposable_local_only",
            "connect_timeout": 3,
        }
        with (
            psycopg.connect(dbname="test_lot1_import_test", **params) as source,
            psycopg.connect(dbname=destination, **params) as restored,
        ):
            original = fingerprint(source)
            self.assertEqual(original, fingerprint(restored))
            source_id = target_identity(database_connection=source)["identity_sha256"]
            restored_id = target_identity(database_connection=restored)[
                "identity_sha256"
            ]
            self.assertNotEqual(source_id, restored_id)
        emit(
            "restoration",
            {
                "dump_sha256": hashlib.sha256(dumped).hexdigest(),
                "source_target_sha256": source_id,
                "restored_target_sha256": restored_id,
                "verification_sha256": hashlib.sha256(
                    json.dumps(original, sort_keys=True).encode()
                ).hexdigest(),
                "table_count": len(original["tables"]),
                "constraints_equal": True,
                "removed_rows": 0,
            },
        )
