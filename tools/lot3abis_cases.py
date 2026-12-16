"""Profils appariés réels, compatibilité de formats et observations passives."""

import copy
import importlib.util
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from django.apps import apps
from django.db import close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase
from reconciliation.business import correct_inventory
from reconciliation.models import (
    Campaign,
    CampaignAction,
    CampaignSageEntry,
    LineReview,
    ReviewEvent,
)

from reconciliation.history import store_evidence_batch
from reconciliation_contract import digest
from tools.lot2_cases import business_state, emit, no_old_inventory
from tools.lot3a_cases import SyntheticFixture


def optimized():
    return importlib.util.find_spec("reconciliation.history_content") is not None


def process_memory():
    # Compteurs du processus Windows, sans dépendance ni échantillonnage actif.
    if os.name != "nt":
        return {"rss": None, "peak": None}
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD)] + [
            (name, ctypes.c_size_t)
            for name in (
                "peak_working",
                "working",
                "peak_paged",
                "paged",
                "peak_nonpaged",
                "nonpaged",
                "pagefile",
                "peak_pagefile",
            )
        ]

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    get_process = ctypes.windll.kernel32.GetCurrentProcess
    get_process.restype = wintypes.HANDLE
    get_memory = ctypes.windll.psapi.GetProcessMemoryInfo
    get_memory.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    if not get_memory(get_process(), ctypes.byref(counters), counters.cb):
        raise OSError("Compteur mémoire Windows indisponible")
    return {"rss": counters.working, "peak": counters.peak_working}


def legacy_writer():
    root = Path(__file__).resolve().parents[1]
    if ".work_app" in root.parts:
        root = root.parents[2]
    filename = (
        root
        / ".work_app/lot3abis/A/app-suivi-reconciliation/reconciliation/history_sources.py"
    )
    spec = importlib.util.spec_from_file_location(
        "reconciliation._lot3abis_legacy", filename
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def logical_sources(campaign):
    from reconciliation.history_sources import pack, source_rows

    rows = source_rows(campaign)
    if rows is None:
        raise AssertionError("Une source de continuité attendue manque")
    return [
        {
            "inventory": pack(row),
            "sage": [pack(entry) for entry in row._history_sage.values()],
        }
        for row in rows
    ]


class FormatCompatibility(TestCase):
    def test_occurrences_legacy_chain_replay_and_rollback(self):
        from accounts.models import User
        from projects.models import Project, ProjectPortfolio
        from reconciliation.models import HistoryEvidence, HistorySource

        from reconciliation import history_sources

        user = User.objects.create_user("synthétique-formats")
        project = Project.objects.create(code="P", label="Synthétique")
        ProjectPortfolio.objects.create(user=user, project=project)
        fixture = SyntheticFixture()
        try:
            old_capture = (
                legacy_writer().capture_campaign
                if optimized()
                else history_sources.capture_campaign
            )
            with patch.object(history_sources, "capture_campaign", old_capture):
                first = fixture.load(8, "individual", "Ancien format")
            prior = list(HistoryEvidence.objects.order_by("pk").values())
            self.assertTrue(
                all(
                    source.payload["version"] == 1
                    for source in HistorySource.objects.filter(campaign=first)
                )
            )
            with no_old_inventory([first.pk]):
                second = fixture.load(8, "individual", "Nouveau format")
            decoded = logical_sources(second)
            for row in decoded:
                for sage in row["sage"]:
                    current = CampaignSageEntry.objects.get(pk=sage["id"])
                    self.assertEqual(sage, history_sources.pack(current))
                    self.assertEqual(sage["campaign_id"], second.pk)
            self.assertEqual(
                prior,
                list(
                    HistoryEvidence.objects.filter(pk__in=[r["key"] for r in prior])
                    .order_by("pk")
                    .values()
                ),
            )
            counts = (
                CampaignAction.objects.count(),
                ReviewEvent.objects.count(),
                HistoryEvidence.objects.count(),
                HistorySource.objects.count(),
            )
            with self.assertRaises(RuntimeError), transaction.atomic():
                inventory = second.inventory.order_by("pk").first()
                correct_inventory(
                    inventory.pk,
                    user,
                    reason="AMOUNT",
                    amount="90",
                    comment="Annulé par rollback",
                    expected_version=inventory.business_version,
                )
                raise RuntimeError("échec synthétique")
            self.assertEqual(
                counts,
                (
                    CampaignAction.objects.count(),
                    ReviewEvent.objects.count(),
                    HistoryEvidence.objects.count(),
                    HistorySource.objects.count(),
                ),
            )
            replay = fixture.load(8, "individual", "Nouveau format")
            self.assertEqual(replay.pk, second.pk)
            emit("mixed-format-business", business_state())
            emit("mixed-format-sources", decoded)
            if optimized():
                from reconciliation.history_content import (
                    fetch_proofs,
                    sage_content,
                    sage_row,
                )

                packed = history_sources.pack(
                    CampaignSageEntry.objects.order_by("pk").first()
                )
                shared = sage_content(packed)
                key = store_evidence_batch([shared])[0]
                # Deux occurrences ont le même contenu sans partager leur identité.
                self.assertEqual(
                    sage_row(fetch_proofs([key])[key], 900001, second.pk)["id"], 900001
                )
                self.assertEqual(
                    sage_row(fetch_proofs([key])[key], 900002, first.pk)["campaign_id"],
                    first.pk,
                )
                altered = copy.deepcopy(shared)
                altered["row"]["amount"] = "-0.123456789"
                self.assertNotEqual(digest(shared), store_evidence_batch([altered])[0])
                self.assertNotEqual(digest({"value": None}), digest({"value": ""}))
                self.assertNotEqual(digest({"value": 0}), digest({"value": False}))
                self.assertTrue(
                    all(
                        source.payload["version"] == 2
                        for source in HistorySource.objects.filter(campaign=second)
                    )
                )
                # Un contenu partagé manquant n'accorde jamais une couverture.
                from reconciliation.retention import projection_coverage

                with transaction.atomic():
                    source = HistorySource.objects.filter(campaign=second).first()
                    source.payload["inventory"]["data_ref"] = "f" * 64
                    source.payload.pop("sha256")
                    source.payload["sha256"] = digest(source.payload)
                    source.save()
                    self.assertIsNone(history_sources.source_rows(second))
                    self.assertFalse(projection_coverage(second)["complete"])
                    transaction.set_rollback(True)
        finally:
            fixture.close()


class ConcurrencySafety(TransactionTestCase):
    def test_identical_contents_concurrently(self):
        from reconciliation.models import HistoryEvidence

        barrier = Barrier(2)
        shared = {
            "format": "atlas-data-v1",
            "data": {"project_code": "SYNTHETIC", "amount": "0.000000000"},
        }

        def save(number):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                with transaction.atomic():
                    return store_evidence_batch([shared, {"distinct": number}])
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(save, n) for n in (1, 2)]
            results = [future.result(timeout=20) for future in futures]
        self.assertEqual(results[0][0], results[1][0])
        self.assertEqual(HistoryEvidence.objects.count(), 3)
        self.assertEqual(HistoryEvidence.objects.get(pk=digest(shared)).payload, shared)


class ProfileFixture(SyntheticFixture):
    """Hypothèses synthétiques explicites, aucune statistique locale de taux AUTO fiable."""

    def bundle(self, inventory=None, proposals=None, **kwargs):
        rows, proposals = copy.deepcopy(inventory), copy.deepcopy(proposals)
        if self.profile == "auto":
            for n, (row, proposal) in enumerate(zip(rows, proposals, strict=True)):
                label = f"Mission P — écriture distincte I{n}"
                row["Libellé ATLAS"] = label
                proposal["atlas"][0]["Libellé ATLAS"] = label
                proposal["evidence"][0]["rows"][0]["Libellé pièce"] = label
        if self.profile == "mixed":
            # 50 % AUTO stables, 25 % sans décision, 12,5 % SAGE modifié,
            # 12,5 % susceptibles d'intervention humaine (sur AUTO antérieure).
            for n, (row, proposal) in enumerate(zip(rows, proposals, strict=True)):
                label = f"Activité {n:04d} — pièce I{n} " + (
                    f"libellé-{n}-" * (1 + n % 23)
                )
                label = label[
                    :240
                ]  # Limite métier existante des libellés de transaction.
                row["Libellé ATLAS"] = label
                proposal["atlas"][0]["Libellé ATLAS"] = label
                sage = proposal["evidence"][0]["rows"][0]
                sage["Libellé pièce"] = label
                if 128 <= n < 192:
                    proposal.pop("auto_validation", None)
                if 192 <= n < 224 and self.step >= 3:
                    sage["Charges (Dépenses)"] = str(n + 102)
                    proposal["sage_total"] = str(n + 102)
        return super().bundle(inventory=rows, proposals=proposals, **kwargs)

    def load_profile(self, count, profile, step):
        self.profile, self.step = profile, step
        return self.load(
            count, "individual", f"Profil {profile} — actualisation {step}"
        )


class StorageStudy(TestCase):
    def test_auto(self):
        self.study("auto", 192)

    def test_mixed(self):
        self.study("mixed", 256)

    def study(self, profile, count):
        from accounts.models import User
        from projects.models import Project, ProjectPortfolio
        from reconciliation.models import HistoryEvidence, HistorySource

        user = User.objects.create_user("mesure-appariée")
        project = Project.objects.create(code="P", label="Mesure")
        ProjectPortfolio.objects.create(user=user, project=project)
        fixture = ProfileFixture()
        phases = []
        duration, query_count, sql_seconds = 0.0, 0, 0.0
        rss_start = process_memory()["rss"]

        def observe(execute, sql, params, many, context):
            nonlocal query_count, sql_seconds
            query_count += 1
            started = time.perf_counter()
            try:
                return execute(sql, params, many, context)
            finally:
                sql_seconds += time.perf_counter() - started

        def capture(name):
            relations = {}
            with connection.cursor() as cursor:
                for model in apps.get_app_config("reconciliation").get_models():
                    table = model._meta.db_table
                    cursor.execute(
                        "SELECT pg_total_relation_size(%s::regclass), pg_table_size(%s::regclass), pg_indexes_size(%s::regclass), CASE WHEN c.reltoastrelid=0 THEN 0 ELSE pg_total_relation_size(c.reltoastrelid) END FROM pg_class c WHERE c.oid=%s::regclass",
                        [table] * 4,
                    )
                    total, heap, indexes, toast = cursor.fetchone()
                    relations[model._meta.label] = {
                        "total": total,
                        "table_with_toast": heap,
                        "indexes": indexes,
                        "toast_already_in_table": toast,
                        "rows": getattr(
                            model, "all_objects", model._default_manager
                        ).count(),
                    }
            references = Counter()
            for source in HistorySource.objects.iterator(chunk_size=500):
                references.update(source.payload.get("sage", {}).values())
                key = source.payload["inventory"].get("data_ref")
                if key:
                    references.update([key])
            for event in ReviewEvent.objects.iterator(chunk_size=500):
                key = event.historical_context.get("evidence")
                if key:
                    references.update([key])
            proof_formats = Counter(
                proof.payload.get("format", "legacy")
                for proof in HistoryEvidence.objects.iterator(chunk_size=500)
            )
            phases.append(
                {
                    "phase": name,
                    "relations": relations,
                    "duration": duration,
                    "queries": query_count,
                    "sql_seconds": sql_seconds,
                    "rss_bytes": process_memory()["rss"],
                    "peak_rss_bytes": process_memory()["peak"],
                    "rss_initial_bytes": rss_start,
                    "references": sum(references.values()),
                    "distinct_referenced": len(references),
                    "proof_formats": dict(proof_formats),
                    "validated_auto": LineReview.objects.filter(
                        state="VALIDATED", validation_source="AUTO"
                    ).count(),
                    "review_events": ReviewEvent.objects.count(),
                    "actions": CampaignAction.objects.count(),
                }
            )
            emit(f"{profile}-physical", phases)
            emit(
                f"{profile}-business-{name}",
                business_state() if Campaign.objects.exists() else {},
            )
            if Campaign.objects.exists():
                campaign = Campaign.objects.get(is_current=True)
                from reconciliation.history_sources import pack

                for logical in logical_sources(campaign):
                    for entry in logical["sage"]:
                        self.assertEqual(
                            entry, pack(CampaignSageEntry.objects.get(pk=entry["id"]))
                        )
                emit(f"{profile}-sources-{name}", logical_sources(campaign))

        try:
            capture("empty")
            for step in range(1, 5):
                started = time.perf_counter()
                with connection.execute_wrapper(observe):
                    campaign = fixture.load_profile(count, profile, step)
                duration = time.perf_counter() - started
                capture(f"campaign_{step}")
                if profile == "auto":
                    self.assertEqual(
                        LineReview.objects.filter(
                            state="VALIDATED", validation_source="AUTO"
                        ).count(),
                        count,
                    )
                if profile == "mixed" and step == 1:
                    # Interventions sur 8 AUTO antérieures, puis annulation avant actualisation.
                    started = time.perf_counter()
                    with connection.execute_wrapper(observe):
                        for n in range(224, 232):
                            row = campaign.inventory.get(source_id=f"I{n}")
                            correct_inventory(
                                row.pk,
                                user,
                                reason="AMOUNT",
                                amount=str(n + 90),
                                comment=f"Justification synthétique {n}",
                                expected_version=row.business_version,
                            )
                    duration = time.perf_counter() - started
                    capture("human_corrections")
                if profile == "mixed" and step == 1:
                    started = time.perf_counter()
                    with connection.execute_wrapper(observe):
                        row = campaign.inventory.get(source_id="I224")
                        correct_inventory(
                            row.pk,
                            user,
                            cancel=True,
                            comment="Annulation synthétique",
                            expected_version=row.business_version,
                        )
                    duration = time.perf_counter() - started
                    capture("human_cancel")
        finally:
            fixture.close()
