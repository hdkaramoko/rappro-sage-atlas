"""Le suivi sur disque ne doit pas interrompre une importation métier."""

import json
import os
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from .progress import ImportProgress, read_progress_file


class ProgressTests(SimpleTestCase):
    def setUp(self):
        """Isole les fichiers de suivi des véritables imports."""
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)
        self.progress = ImportProgress(self.path)

    def test_temporary_windows_lock_retries(self):
        """Un refus transitoire est suivi d'un remplacement atomique réussi."""
        replace = os.replace
        attempts = 0

        def locked_once(source, target):
            """Simule une lecture Windows concurrente au premier remplacement."""
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise PermissionError(5, "Accès refusé")
            replace(source, target)

        with (
            patch("imports_app.progress.os.replace", side_effect=locked_once),
            patch("imports_app.progress.time.sleep"),
        ):
            self.progress("Inventaire", 500)
        self.assertEqual(attempts, 2)
        self.assertEqual(read_progress_file(self.path)["completed"], 500)

    def test_persistent_lock_keeps_last_snapshot_and_recovers(self):
        """Un verrou persistant conserve l'ancien JSON et permet la mesure suivante."""
        self.progress("Inventaire", 500)
        with (
            patch(
                "imports_app.progress.os.replace", side_effect=PermissionError(5, "Accès refusé")
            ) as replace,
            patch("imports_app.progress.time.sleep"),
        ):
            self.progress("Inventaire", 1000)
        self.assertEqual(replace.call_count, 3)
        self.assertEqual(read_progress_file(self.path)["completed"], 500)
        last = json.loads((self.path / "import.log").read_text(encoding="utf-8").splitlines()[-1])
        self.assertIn("progress_warning", last)
        self.progress("Inventaire", 1500)
        self.assertEqual(read_progress_file(self.path)["completed"], 1500)

    def test_unavailable_tracking_directory_is_nonfatal(self):
        """L'échec simultané du JSON et du journal ne remonte pas au worker."""
        progress = ImportProgress(self.path / "absent")
        progress("Publication", 10)
        self.assertEqual(progress.completed, 10)

    def test_resumable_progress_uses_only_current_attempt_while_running(self):
        from .jobs import read_progress

        job = SimpleNamespace(pk="job", protocol_version=1, state="IMPORTING", storage_backend="filesystem",
                              active=True, storage_retry={},
                              generation=uuid.uuid4(), phase="Finalisation et publication atomiques",
                              checkpoint={"counts": {"inventory": 500}})
        directory = self.path / job.pk
        directory.mkdir()
        progress = ImportProgress(directory, generation=job.generation)
        with override_settings(MATCHING_JOB_ROOT=self.path):
            progress("Observations absentes en cours", 100)
            live = read_progress(job)
            self.assertEqual(live["phase"], "Observations absentes en cours")
            self.assertEqual(live["completed"], 100)
            self.assertEqual(live["checkpoint_completed"], 500)
            self.assertFalse(live["durable"])
            self.assertIn("updated_at", live)
            for state in ("SUCCESS", "RETRYABLE", "INTERRUPTED", "QUEUED"):
                job.state = state
                self.assertEqual(read_progress(job)["phase"], job.phase)
                self.assertTrue(read_progress(job)["durable"])
            job.state = "IMPORTING"
            job.generation = uuid.uuid4()
            self.assertEqual(read_progress(job)["phase"], job.phase)
            progress("Préparation : inventory", 500, durable=True)
            job.generation = uuid.UUID(progress.generation)
            self.assertTrue(read_progress(job)["durable"])
