"""Mesure reproductible du seul écrivain Excel sur des lignes synthétiques.

Aucune base Django ouverte. Lancer depuis la racine du dépôt avec le Python
de l'application. Les sorties privées se trouvent dans .work_app/jdd-export/.
"""

import json
import sys
import tracemalloc
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app-suivi-reconciliation"))

from openpyxl import load_workbook  # noqa: E402
from reconciliation_contract.corrected_jdd import HEADERS  # noqa: E402

from reconciliation.corrected_jdd_excel import write_corrected_jdd  # noqa: E402


def rows(count):
    for index in range(count):
        yield {
            **dict.fromkeys(HEADERS),
            "Code projet": f"P{index % 10:03}",
            "Année": 2026,
            "Id": f"{index:09}",
            "Date comptable": "2026-12-13",
            "Statut BAP": "Comptabilisé",
            "Total charges projet (€)": "100.00",
            "Total charges SAGE (€)": "100.00",
            "Ecart comptable": "0",
            "Commentaires": "Exemple synthétique — aucune donnée réelle",
        }


def main():
    folder = ROOT / ".work_app" / "jdd-export"
    folder.mkdir(parents=True, exist_ok=True)
    with write_corrected_jdd(rows(3), row_count=3) as output:
        (folder / "JDD_corrige_synthetique_20261213.xlsx").write_bytes(output.read())
    count = 10_000
    tracemalloc.start()
    start = perf_counter()
    with write_corrected_jdd(rows(count), row_count=count) as output:
        duration = perf_counter() - start
        _, peak = tracemalloc.get_traced_memory()
        size = output.seek(0, 2)
        tracemalloc.stop()
        output.seek(0)
        workbook = load_workbook(output, read_only=True)
        reopened = sum(1 for _ in workbook.active.iter_rows(values_only=True)) - 1
        workbook.close()
    result = {
        "component": "écrivain Excel uniquement, sans requête SQL",
        "synthetic": True,
        "rows": count,
        "seconds_with_tracemalloc": round(duration, 3),
        "python_peak_bytes": peak,
        "xlsx_bytes": size,
        "reopened_rows": reopened,
        "sql_queries": 0,
        "limitation": "Ne mesure ni la reconstruction métier ni la mémoire totale du processus.",
    }
    (folder / "writer-measurement.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
