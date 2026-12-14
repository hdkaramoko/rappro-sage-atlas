"""Capture privée de chaque objet synthétique avant rollback de chaque test.

Les champs métier, signatures, montants, dates et ordre des événements sont
conservés. Seuls UUID techniques, empreintes des fichiers synthétiques générés,
mesures d'exécution et dates techniques d'en-tête sont normalisés.
"""

import ast
import json
import os
import re
import subprocess
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import TestCase as UnitTestCase
from unittest.mock import patch

from django.apps import apps
from django.test import TransactionTestCase
from django.test.runner import DiscoverRunner

UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)


class Lot1Runner(DiscoverRunner):
    def run_tests(self, test_labels, **kwargs):
        folder = Path(os.environ["LOT1_ARTIFACT_DIR"])
        snapshots = {}
        original = TransactionTestCase._post_teardown
        original_run = UnitTestCase.run
        tick = [0]
        inventory_context = nullcontext()
        if os.environ.get("LOT1_ORIGINAL_INVENTORY") == "1":
            from reconciliation import campaigns

            root = Path(__file__).resolve().parents[1]
            source = subprocess.check_output([
                "git", "show", "1339ddd41dc0ff51b4db3a946629c83b1f91a00d:app-suivi-reconciliation/reconciliation/campaigns.py"
            ], cwd=root, text=True, encoding="utf-8")
            node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)
                        and n.name == "insert_inventory")
            namespace = dict(campaigns.__dict__)
            exec(compile(ast.Module(body=[node], type_ignores=[]), "lot1-original", "exec"), namespace)  # noqa: S102 -- commit figé, test isolé
            inventory_context = patch.object(campaigns, "insert_inventory", namespace["insert_inventory"])

        def now():
            tick[0] += 1
            return datetime(2026, 12, 13, 12, tzinfo=UTC) + timedelta(microseconds=tick[0])

        def run(test, result=None):
            tick[0] = 0
            return original_run(test, result)

        def capture(test):
            objects = {}
            for model in apps.get_models():
                if model._meta.app_label not in ("reconciliation", "imports_app"):
                    continue
                if model._meta.model_name == "importrevision":
                    continue
                rows = list(model.objects.order_by("pk").values())
                if rows:
                    objects[model._meta.label] = rows
            identifiers = {}

            def stable(value, key=""):
                if key in ("file_hash", "generated_at", "last_validation_seconds", "publication_seconds"):
                    return "<technical-nondeterministic>"
                if isinstance(value, dict):
                    return {stable(str(k)): stable(v, str(k)) for k, v in sorted(value.items(), key=lambda p: str(p[0]))}
                if isinstance(value, (tuple, list)):
                    return [stable(v) for v in value]
                text = str(value)
                if UUID.fullmatch(text):
                    if text not in identifiers:
                        identifiers[text] = f"<technical-uuid-{len(identifiers) + 1}>"
                    return identifiers[text]
                return value

            snapshots[test.id()] = stable(objects)
            return original(test)

        with patch("django.utils.timezone.now", side_effect=now), \
                patch.object(UnitTestCase, "run", run), \
                patch.object(TransactionTestCase, "_post_teardown", capture), inventory_context:
            result = super().run_tests(test_labels, **kwargs)
        (folder / "business-snapshots.json").write_text(
            json.dumps(snapshots, ensure_ascii=False, indent=2, default=str, sort_keys=True), encoding="utf-8"
        )
        return result
