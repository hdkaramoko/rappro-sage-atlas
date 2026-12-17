"""Mini-JDD strictement synthétique, généré par la vraie chaîne Atlas/JSONL."""

from datetime import datetime

from openpyxl import Workbook

from reconciliation_contract.corrected_jdd import HEADERS


def generate(folder, *, omitted=(), conflicting=False):
    import pandas as pd

    from reconciliation.exporters.review import export_review_bundle
    from reconciliation.loaders.atlas import load_atlas
    from reconciliation.matching import match_reconciliations
    from reconciliation.multiples import build_controls
    from reconciliation.transformations.atlas import transform_atlas
    from reconciliation.transformations.sage import transform_sage

    values = dict.fromkeys(HEADERS)
    values.update(
        {
            "Code projet": "P",
            "Année": 2026,
            "Id": "001",
            "Statut BAP": "Envoyé SAGE",
            "Libellé SAGE": "Source SAGE",
            "Code tiers SAGE": "001",
            "N° BAP (SAGE)": "B",
            "N° pièce SAGE": "PIECE-001",
            "Pièce comptable justificative": "JUSTIF-001",
            "Date comptable": datetime(2026, 1, 3),
            "Total charges projet (€)": 100.123456,
            "Total charges SAGE (€)": 0,
            "Code ligne budgétaire": "0002",
            "Nom du tiers": "Tiers synthétique",
            "Commentaires": "=texte littéral",
            "Commentaires sur écart": "initial",
            "Nb unités prévues": 7.5,
            "Prix unitaire prévu": 1.123456,
            "Montant refacturable (€)": 0,
            "Marge (€)": -2,
            "MBO": 42,
            "Date début": datetime(2026, 1, 2, 12, 34, 56),
            "Date d'import": datetime(2026, 1, 3, 10, 11, 12),
            "Modifié le": datetime(2026, 1, 4, 13, 14, 15),
            "Modifié par": "Auteur Atlas",
        }
    )
    workbook = Workbook()
    sheet = workbook.active
    columns = [h for h in HEADERS if h not in omitted]
    sheet.append([*columns, "Libellé ATLAS", "Devise", "Nombre d'unités"])
    for identifier in ("001", 2):
        row_values = {**values, "Id": identifier}
        if conflicting and identifier == 2:
            row_values.update({"Id": "001", "Code projet": "OTHER"})
        sheet.append([row_values[h] for h in columns] + ["Mission synthétique", "EUR", 99])
    # Le signe = est un texte source, pas une formule Excel à calculer.
    if "Commentaires" in columns:
        for row in (2, 3):
            sheet.cell(row, columns.index("Commentaires") + 1).data_type = "s"
    source = folder / "mini_jdd.xlsx"
    workbook.save(source)
    atlas = transform_atlas(load_atlas(source, year=2026))
    sage = transform_sage(
        pd.DataFrame(
            [
                {
                    "Projet": "P",
                    "Libellé pièce": "Mission synthétique",
                    "Code Tiers - Tiers doc Orig": "001",
                    "Référence": "B",
                    "Charges (Dépenses)": 100.12,
                    "Numéro pièce": "DOC",
                    "Date comptable": pd.Timestamp("2026-01-31"),
                }
            ]
        )
    )
    result = match_reconciliations(atlas, sage)
    path = export_review_bundle(
        atlas,
        sage,
        result,
        folder / "mini_jdd.jsonl",
        year=2026,
        controls=build_controls(atlas, sage, result),
        include_sage_inventory=True,
    )
    return path, values


if __name__ == "__main__":
    import json
    import sys
    from pathlib import Path

    from reconciliation_contract.jdd_source import encode

    folder = Path(sys.argv[1])
    path, values = generate(folder)
    (folder / "expected.json").write_text(
        json.dumps({h: encode(h, value) for h, value in values.items()}, ensure_ascii=False),
        encoding="utf-8",
    )
