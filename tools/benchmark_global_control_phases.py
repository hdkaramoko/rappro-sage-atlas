"""Mesure source_controls et la complétion sur des données métier synthétiques.

Même base locale isolée que benchmark_global_controls ; annulation de chaque
mesure pour comparer exactement le même état. Le témoin vient du HEAD figé.
"""

import ast
import hashlib
import json
import subprocess
import time
from unittest.mock import patch

import benchmark_global_controls as bench
from django.db import connection, transaction
from imports_app.metrics import import_metrics
from reconciliation import business_calculation, global_control
from reconciliation.campaigns import insert_inventory
from reconciliation.models import Campaign
from reconciliation.sage_import import insert_sage_batch
from reconciliation_contract import entry_from_sage
from reconciliation_contract.sage_inventory import CAPABILITY, exclusion_policy, inventory_record


def baseline():
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=bench.ROOT).decode().strip()
    source = subprocess.check_output([
        "git", "show", f"{revision}:app-suivi-reconciliation/reconciliation/global_control.py"
    ], cwd=bench.ROOT).decode("utf-8")
    nodes = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)
             and n.name in ("campaign_controls", "initialize_controls")]
    namespace = dict(global_control.__dict__)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "baseline-global-control", "exec"), namespace)
    business_source = subprocess.check_output([
        "git", "show", f"{revision}:app-suivi-reconciliation/reconciliation/business_calculation.py"
    ], cwd=bench.ROOT).decode("utf-8")
    business_namespace = dict(business_calculation.__dict__)
    exec(compile(business_source, "baseline-business-calculation", "exec"), business_namespace)

    def before(*args, **kwargs):
        with patch("reconciliation.business_calculation.business_inputs", business_namespace["business_inputs"]):
            return namespace["initialize_controls"](*args, **kwargs)

    return revision, before


def seed(size):
    campaign = Campaign.objects.create(name="Phase benchmark", scope="global-phase-benchmark", fiscal_year=2026,
        metadata={"schema_version": 3, "capabilities": [CAPABILITY], "amount_field": "total_sage_charges",
                  "tolerance": "0.01", "sage_exclusions": exclusion_policy()})
    for start in range(0, size, 500):
        atlas, sage = [], []
        for i in range(start, min(start + 500, size)):
            document = ("ODG" if i % 4 == 0 else "ODS" if i % 4 == 1 else "FAC") + str(i)
            project = "P" + str(i % 100)
            atlas.append(dict(project_code=project, source_id=str(i), fiscal_year=2026,
                bap_status="Comptabilisé", sage_document_number=document, accounting_date="2026-01-01",
                total_sage_charges="100", total_project_charges="100", sage_third_party_code="T",
                sage_label=f"Libellé {i}", atlas_label=f"Libellé {i}", currency="EUR"))
            sage.append(inventory_record(entry_from_sage({
                "Projet": project, "Numéro pièce": document, "Date comptable": "2026-01-01",
                "Journal": document[:3], "N° de ligne comptable": "1", "N° de ligne Analytique": "1",
                "Charges (Dépenses)": "100", "Code Tiers - Tiers doc Orig": "T",
                "Libellé pièce": f"Libellé {i}", "Devise": "EUR",
            }), exclusion_policy()))
        insert_inventory(campaign, atlas)
        insert_sage_batch(campaign, sage)
    with connection.cursor() as c:
        for table in ("campaigninventory", "campaignsageentry", "campaignglobalcontrol"):
            c.execute("ANALYZE reconciliation_" + table)
    return campaign


def signature(campaign):
    digest = hashlib.sha256()
    count = 0
    for row in campaign.global_controls.order_by("key").values(
        "key", "data", "current_data", "current_state", "has_pending", "sage_incomplete_count"
    ).iterator(chunk_size=100):
        digest.update(json.dumps(row, sort_keys=True, ensure_ascii=False).encode())
        count += 1
    return count, digest.hexdigest()


def main():
    revision, before = baseline()
    report = {"baseline_revision": revision, "synthetic_keys": 5000, "measurements": []}
    path = bench.ROOT / "docs/global_controls_phases_benchmark.json"
    campaign = seed(report["synthetic_keys"])
    for stage in ("source_controls", "global_controls"):
        if stage == "global_controls":
            before(campaign, defer_odg=True)
        for repetition in range(3):
            variants = [("before", before), ("after", global_control.initialize_controls)]
            if repetition % 2:
                variants.reverse()
            for label, function in variants:
                with transaction.atomic():
                    with connection.cursor() as c:
                        c.execute("SET LOCAL work_mem='4MB'")
                        c.execute("SET LOCAL statement_timeout='30s'")
                    started = time.perf_counter()
                    with import_metrics(f"{stage}-{label}") as metrics:
                        function(campaign, defer_odg=stage == "source_controls")
                    record = {"stage": stage, "variant": label, "repetition": repetition,
                              "seconds": time.perf_counter() - started, "metrics": metrics.snapshot()}
                    record["count"], record["signature"] = signature(campaign)
                    report["measurements"].append(record)
                    transaction.set_rollback(True)
                path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
                print(json.dumps({k: v for k, v in record.items() if k != "metrics"}), flush=True)
        signatures = {r["signature"] for r in report["measurements"] if r["stage"] == stage}
        assert len(signatures) == 1, "Différence de résultats avant/après"
    report["equivalence_verified"] = True
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
