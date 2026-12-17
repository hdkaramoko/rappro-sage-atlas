"""Recette 4A : transport réel, persistance, continuité et reprise bornées."""

import copy
import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase, TransactionTestCase

from reconciliation_contract.corrected_jdd import HEADERS
from reconciliation_contract.jdd_source import (
    FIELD,
    MISSING,
    complement,
    encode,
    equivalent,
    manifest,
    read_source,
    validate_complement,
)

from . import test_campaigns as fixtures
from .campaigns import normalize_inventory
from .models import Campaign, HistoryEvidence, HistorySource, LineReview
from .review_import import import_bundle


def sign(records, path):
    from .test_sage_inventory import sign_records

    sign_records(records)
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
    )


class SourceTransportTests(TestCase):
    def test_real_generator_persistence_and_fidelity(self):
        with TemporaryDirectory() as folder:
            import os
            import subprocess
            import sys

            from reconciliation_contract.jdd_source import decode

            root = Path(__file__).resolve().parents[2]
            subprocess.run(
                [sys.executable, "-m", "tools.lot4a_fixtures", folder],
                cwd=root,
                env={**os.environ, "PYTHONPATH": str(root)},
                check=True,
                capture_output=True,
                timeout=60,
            )
            path = Path(folder) / "mini_jdd.jsonl"
            expected = {
                key: decode(value)
                for key, value in json.loads(
                    (Path(folder) / "expected.json").read_text(encoding="utf-8")
                ).items()
            }
            records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(records[0][FIELD]["available"], list(HEADERS))
            self.assertNotIn("_jdd_source_raw", path.read_text(encoding="utf-8"))
            import_bundle(path)
            campaign = Campaign.objects.get(is_current=True)
            for observation in campaign.inventory.order_by("source_id"):
                values, unavailable = read_source(
                    observation.data, observation.jdd_source, campaign.metadata
                )
                self.assertEqual(unavailable, ())
                for column in HEADERS:
                    value = (
                        expected[column]
                        if column != "Id"
                        else ("001" if observation.source_id == "001" else 2)
                    )
                    self.assertTrue(
                        equivalent(encode(column, values[column]), encode(column, value)), column
                    )
                self.assertEqual(values["Total charges projet (€)"], Decimal("100.123456"))
                self.assertEqual(observation.data["total_project_charges"], "100.12")
                self.assertTrue(MISSING.issubset(observation.jdd_source["values"]))
                exceptions = {"Total charges projet (€)"}
                if observation.source_id == "2":
                    exceptions.add("Id")
                self.assertEqual(set(observation.jdd_source["values"]), MISSING | exceptions)
                self.assertNotIn("jdd_source", observation.data)
            broken = copy.deepcopy(records)
            del broken[1][FIELD]["values"]["Commentaires"]
            sign(broken, path)
            with self.assertRaises(ValidationError):
                import_bundle(path)
            self.assertEqual(Campaign.objects.count(), 1)
            # L'empreinte du flux couvre aussi les champs descriptifs.
            tampered = copy.deepcopy(records)
            tampered[1][FIELD]["values"]["Commentaires"]["value"] = "altéré"
            path.write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in tampered),
                encoding="utf-8",
            )
            with self.assertRaises(ValidationError):
                import_bundle(path)
            self.assertEqual(Campaign.objects.count(), 1)
            for mode in ("unknown", "no_manifest", "no_complement"):
                incompatible = copy.deepcopy(records)
                if mode == "unknown":
                    incompatible[0][FIELD]["version"] = "unknown"
                elif mode == "no_manifest":
                    del incompatible[0][FIELD]
                else:
                    del incompatible[1][FIELD]
                sign(incompatible, path)
                with self.assertRaises(ValidationError):
                    import_bundle(path)
            self.assertEqual(Campaign.objects.count(), 1)
            from django.db import connection

            logical_bytes = sum(
                len(json.dumps(row.jdd_source, ensure_ascii=False).encode())
                for row in campaign.inventory.all()
            )
            print(
                f"4A mini-campagne : 2 observations, complément JSON logique={logical_bytes} octets"
            )
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT sum(pg_column_size(data)), sum(pg_column_size(jdd_source)) "
                        "FROM reconciliation_campaigninventory WHERE campaign_id=%s",
                        [campaign.pk],
                    )
                    business_bytes, source_bytes = cursor.fetchone()
                print(
                    f"4A PostgreSQL : data={business_bytes}, "
                    f"jdd_source={source_bytes} octets (2 lignes)"
                )

    def test_manifest_null_zero_types_identity_and_conflicts(self):
        from .test_campaigns import atlas

        data = normalize_inventory(atlas(), extended=True)
        availability = manifest(HEADERS)
        source = {h: encode(h, None) for h in HEADERS}
        source.update(
            {
                "Code projet": encode("Code projet", "P"),
                "Année": encode("Année", 2026),
                "Id": encode("Id", "A"),
                "Marge (€)": encode("Marge (€)", 0),
            }
        )
        stored = complement(source, data, availability)
        validate_complement(stored, data, availability)
        values, missing = read_source(data, stored, {"schema_version": 3, FIELD: availability})
        self.assertIsNone(values["Commentaires"])
        self.assertEqual(values["Marge (€)"], 0)
        self.assertFalse(missing)
        for mutate in (
            lambda s: s.update(version="unknown"),
            lambda s: s.update(identity=["OTHER", 2026, "A"]),
            lambda s: s["values"].update({"Date début": {"type": "date", "value": "invalid"}}),
            lambda s: s["values"].update({"Marge (€)": {"type": "number", "value": "NaN"}}),
        ):
            broken = copy.deepcopy(stored)
            mutate(broken)
            with self.assertRaises(ValueError):
                validate_complement(broken, data, availability)
        with self.assertRaises(ValueError):
            read_source(
                data, stored, {"schema_version": 3, FIELD: manifest(HEADERS, conflicting_ids=1)}
            )
        values, missing = read_source(data, {}, {})
        self.assertIn("Commentaires", missing)
        self.assertNotIn("Marge (€)", values)


class DescriptiveContinuityTests(TestCase):
    setUp = fixtures.CampaignTests.setUp
    bundle = fixtures.CampaignTests.bundle
    validate = fixtures.CampaignTests.validate

    def load(self, description=None, **kwargs):
        path = self.bundle(**kwargs)
        if description is not None:
            records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
            availability = manifest(["Code projet", "Année", "Id", "Commentaires"])
            records[0][FIELD] = availability
            for record in records:
                if record.get("type") == "inventory":
                    data = normalize_inventory(record["atlas"], extended=True)
                    record[FIELD] = complement(
                        {
                            "Code projet": encode("Code projet", "P"),
                            "Année": encode("Année", 2026),
                            "Id": encode("Id", "A"),
                            "Commentaires": encode("Commentaires", description),
                        },
                        data,
                        availability,
                    )
            sign(records, path)
        import_bundle(path)
        return Campaign.objects.get(is_current=True)

    def test_legacy_then_descriptive_changes_keep_decision_and_business_signature(self):
        legacy = self.load()
        self.assertEqual(legacy.inventory.get().jdd_source, {})
        self.validate()
        initial_effective = copy.deepcopy(legacy.reviews.get().decision["effective"])
        initial_proofs = set(
            HistoryEvidence.objects.filter(payload__format="atlas-data-v1").values_list(
                "key", flat=True
            )
        )
        from .review import signature

        old_signature = signature(LineReview.objects.get())
        for text in ("premier", "nouveau commentaire"):
            current = self.load(text)
            observation = current.inventory.get()
            self.assertEqual(observation.change, "UNCHANGED")
            self.assertEqual(observation.differences, {})
            review = current.reviews.get()
            self.assertEqual(review.comparison, "CARRIED")
            self.assertEqual(review.decision["state"], "VALIDATED")
            self.assertEqual(review.decision["effective"], initial_effective)
            self.assertEqual(
                set(
                    HistoryEvidence.objects.filter(payload__format="atlas-data-v1").values_list(
                        "key", flat=True
                    )
                ),
                initial_proofs,
            )
            self.assertEqual(signature(LineReview.objects.get()), old_signature)
            self.assertEqual(LineReview.objects.get().state, "VALIDATED")
            values, missing = read_source(
                observation.data, observation.jdd_source, current.metadata
            )
            self.assertEqual(values["Commentaires"], text)
            self.assertEqual(len(missing), 27)
            self.assertNotIn(
                FIELD, json.dumps(list(HistorySource.objects.values_list("payload", flat=True)))
            )
            self.assertNotIn(
                text, json.dumps(list(HistoryEvidence.objects.values_list("payload", flat=True)))
            )
        # Le moteur conserve la détection d'un vrai changement financier.
        from .test_campaigns import atlas, proposal

        changed = atlas(**{"Total charges projet (€)": "101"})
        current = self.load("texte", inventory=[changed], proposals=[proposal([changed])])
        self.assertEqual(current.inventory.get().change, "CHANGED")
        from .review import is_current

        self.assertFalse(is_current(LineReview.objects.get()))

        # Changement réel de la preuve SAGE, indépendamment du descriptif.
        current = self.load("texte", proposals=[proposal([atlas()], sage_total="101")])
        self.assertFalse(is_current(LineReview.objects.get()))


class DescriptiveResumeTests(TransactionTestCase):
    def test_committed_batch_rollback_resume_and_replay(self):
        from unittest.mock import patch

        from imports_app import test_resumable as helpers
        from imports_app.resumable import _stage_batch

        helpers.ResumableImportTests.setUp(self)
        self.records = lambda: helpers.ResumableImportTests.records(self)
        records = self.records()
        availability = manifest(["Code projet", "Année", "Id", "Commentaires"])
        records[0][FIELD] = availability
        for record in records:
            if record.get("type") == "inventory":
                data = normalize_inventory(record["atlas"], extended=True)
                record[FIELD] = complement(
                    {
                        "Code projet": encode("Code projet", "P"),
                        "Année": encode("Année", 2026),
                        "Id": encode("Id", data["source_id"]),
                        "Commentaires": encode("Commentaires", "repris " + data["source_id"]),
                    },
                    data,
                    availability,
                )
        job, path = helpers.ResumableImportTests.job(self, records)

        def execute(progress=lambda *a, **k: None):
            return helpers.ResumableImportTests.execute(self, job, path, progress)

        def crash(*args, **kwargs):
            raise helpers.KilledWorker()

        with self.assertRaises(helpers.KilledWorker):
            execute(crash)
        stage = Campaign.all_objects.get(job=job)
        job.refresh_from_db()
        self.assertEqual(stage.inventory.count(), 2)
        before = list(stage.inventory.order_by("pk").values("pk", "data", FIELD))
        offset = job.next_offset

        def rollback(*args, **kwargs):
            _stage_batch(*args, **kwargs)
            crash()

        with (
            patch("imports_app.resumable._stage_batch", rollback),
            self.assertRaises(helpers.KilledWorker),
        ):
            execute()
        job.refresh_from_db()
        self.assertEqual(job.next_offset, offset)
        self.assertEqual(list(stage.inventory.order_by("pk").values("pk", "data", FIELD)), before)
        execute()
        self.assertEqual(Campaign.objects.get(is_current=True).pk, stage.pk)
        self.assertEqual(stage.inventory.count(), 5)
        for row in stage.inventory.all():
            source, _ = read_source(row.data, row.jdd_source, stage.metadata)
            self.assertEqual(source["Commentaires"], "repris " + row.source_id)
        with self.assertRaises(ValidationError):
            execute()
        self.assertEqual(stage.inventory.count(), 5)


class DescriptiveSQLiteFileTests(SimpleTestCase):
    def test_private_sqlite_publication_copies_complement(self):
        import os
        import subprocess
        import sys

        root = Path(__file__).resolve().parents[2]
        with TemporaryDirectory() as folder:
            result = subprocess.run(
                [sys.executable, "-m", "tools.lot4a_fixtures", folder],
                cwd=root,
                env={**os.environ, "PYTHONPATH": str(root)},
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run(
                [sys.executable, "-m", "imports_app.jdd_source_sqlite_scenario", folder],
                cwd=root / "app-suivi-reconciliation",
                capture_output=True,
                text=True,
                timeout=90,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
