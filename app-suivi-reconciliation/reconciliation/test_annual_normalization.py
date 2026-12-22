"""Microcampagne réellement produite par le CLI, importée et exportée sans adaptation."""

import hashlib
import json
import shutil
import subprocess
import sys
import uuid
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
from django.test import TransactionTestCase, override_settings
from openpyxl import load_workbook
from reconciliation_contract.corrected_jdd import HEADERS
from reconciliation_contract.jdd_source import read_source

from imports_app.jobs import worker_lock
from imports_app.models import MatchingJob
from imports_app.resumable import staged_postgres_import, verify_source

from .corrected_jdd import reconstruct_jdd
from .corrected_jdd_excel import write_corrected_jdd
from .models import Campaign
from .review_import import import_bundle


class AnnualNormalizationTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fixture = TemporaryDirectory()
        cls.addClassCleanup(cls.fixture.cleanup)
        cls.root = Path(cls.fixture.name)
        rows = [
            {"Id": "1524602", "Année": 2025, "Date comptable": "27/04/2026",
             "N° pièce SAGE": "FAF0126041292", "N° BAP (SAGE)": "BAPPJT251206726",
             "Total charges projet (€)": 188438.29, "Total charges SAGE (€)": 188438.29},
            {"Id": "CLASSIC", "Année": 2026, "Date comptable": "01/02/2026",
             "N° pièce SAGE": "FAF0126020001", "N° BAP (SAGE)": "BAPPJT260200001",
             "Total charges projet (€)": 10, "Total charges SAGE (€)": 10},
        ]
        for row in rows:
            row.update({"Code projet": "18DDU0C052", "Statut BAP": "Comptabilisé",
                        "Code tiers SAGE": "001", "Devise": "EUR", "Libellé ATLAS": "Mission"})
        pd.DataFrame(rows).reindex(columns=[*HEADERS, "Devise", "Libellé ATLAS"]).to_excel(cls.root / "atlas.xlsx", index=False)
        pd.DataFrame({"Code projet": ["18DDU0C052"]}).to_excel(cls.root / "matrix.xlsx", index=False)
        pd.DataFrame([
            {"Projet": row["Code projet"], "Numéro pièce": row["N° pièce SAGE"],
             "Date comptable": row["Date comptable"], "Journal": "ACH", "N° de ligne comptable": str(i),
             "N° de ligne Analytique": "01", "Charges (Dépenses)": row["Total charges SAGE (€)"],
             "Code Tiers - Tiers doc Orig": "001", "Libellé pièce": "Mission",
             "Référence": row["N° BAP (SAGE)"], "Devise": "EUR"}
            for i, row in enumerate(rows)
        ]).to_csv(cls.root / "sage.csv", sep=";", index=False)
        repository = Path(__file__).resolve().parents[2]
        subprocess.run([
            sys.executable, "-m", "reconciliation.main", "--atlas", str(cls.root / "atlas.xlsx"),
            "--sage", str(cls.root / "sage.csv"), "--matrix-projects", str(cls.root / "matrix.xlsx"),
            "--year", "2026", "--review-output", str(cls.root / "campaign.jsonl"),
        ], cwd=repository, check=True, capture_output=True, timeout=60)

    def check_inventory(self):
        campaign = Campaign.objects.get(is_current=True)
        item = campaign.inventory.get(source_id="1524602")
        values, missing = read_source(item.data, item.jdd_source, campaign.metadata)
        self.assertFalse(missing)
        self.assertEqual(values["Année"], Decimal(2026))
        self.assertEqual(values["N° pièce SAGE"], "FAF0126041292")
        self.assertEqual(values["N° BAP (SAGE)"], "BAPPJT251206726")
        self.assertEqual(values["Total charges SAGE (€)"], Decimal("188438.29"))
        self.assertEqual(item.business_key, "18DDU0C052::2026::1524602")
        return campaign

    def test_direct_import_and_excel_31_columns(self):
        records = [json.loads(line) for line in (self.root / "campaign.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(records[0]["schema_version"], 3)
        self.assertEqual(records[0]["capabilities"], ["sage_inventory_v1", "odg_initial_groups_v1"])
        self.assertNotIn("annual_selection", records[0])
        import_bundle(self.root / "campaign.jsonl")
        campaign = self.check_inventory()
        rows = list(reconstruct_jdd(campaign, ["18DDU0C052"]))
        self.assertEqual(len(rows), 2)
        with write_corrected_jdd((row.as_source() for row in rows), row_count=2) as output:
            workbook = load_workbook(output)
            self.assertEqual(tuple(cell.value for cell in workbook.active[1]), HEADERS)
            values = [dict(zip(HEADERS, row)) for row in workbook.active.iter_rows(min_row=2, values_only=True)]
            recovered = next(row for row in values if str(row["Id"]) == "1524602")
            self.assertEqual(recovered["Année"], 2026)
            self.assertEqual(recovered["N° pièce SAGE"], "FAF0126041292")
            self.assertEqual(recovered["Total charges SAGE (€)"], 188438.29)
            workbook.close()

    def test_asynchronous_staging_accepts_same_generated_bundle(self):
        with TemporaryDirectory() as folder, override_settings(MATCHING_JOB_ROOT=Path(folder), MATCHING_IMPORT_BATCH_SIZE=2):
            job = MatchingJob.objects.create(bundle_name="annual.jsonl", state="QUEUED", generation=uuid.uuid4())
            directory = Path(folder) / str(job.pk)
            directory.mkdir()
            path = directory / "propositions.jsonl"
            shutil.copyfile(self.root / "campaign.jsonl", path)
            job.file_hash = hashlib.sha256(path.read_bytes()).hexdigest()
            job.source_size = path.stat().st_size
            job.save()
            with worker_lock():
                header, *_ = verify_source(path, job)
                staged_postgres_import(path, job, header, lambda *args, **kwargs: None)
            self.check_inventory()
