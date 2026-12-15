"""Tiny fictitious Atlas/Sage/Excel campaign for Matrice acceptance tests."""

import sys
from pathlib import Path

import pandas as pd

from reconciliation.main import main


def generate(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    atlas, sage, matrix = (
        folder / name for name in ("JDD.xlsx", "ZLISTPJT.csv", "Projets_matrice.xlsx")
    )
    pd.DataFrame(
        [
            {
                "Id": "A1",
                "Code projet": "P01",
                "Année": 2026,
                "Statut BAP": "Envoyé SAGE",
                "Total charges projet (€)": 100,
                "Total charges SAGE (€)": 100,
                "N° BAP (SAGE)": "B1",
                "N° pièce SAGE": "FAC1",
                "Date comptable": "2026-01-03",
            },
            {
                "Id": "A2",
                "Code projet": "P02",
                "Année": 2026,
                "Statut BAP": "Envoyé SAGE",
                "Total charges projet (€)": 200,
                "Total charges SAGE (€)": 200,
                "N° pièce SAGE": "",
                "Date comptable": "2026-01-03",
            },
        ]
    ).to_excel(atlas, index=False)
    sage.write_text(
        "Projet;Numéro pièce;Date comptable;Charges (Dépenses);Journal;N° de ligne comptable;N° de ligne Analytique;Référence;Libellé pièce\n"
        "P01;FAC1;2026-01-03;100;ACH;1;1;B1;Facture test\n"
        "P03;ODS3;2026-01-03;-300;ODS;1;1;;Salaire test\n",
        encoding="utf-8",
    )
    pd.DataFrame({"Code projet": ["P01", " p01 ", "P03", "P99"]}).to_excel(
        matrix, index=False
    )
    output = folder / "matrix.jsonl"
    if (
        main(
            [
                "--atlas",
                str(atlas),
                "--sage",
                str(sage),
                "--matrix-projects",
                str(matrix),
                "--review-output",
                str(output),
                "--year",
                "2026",
            ]
        )
        != 0
    ):
        raise RuntimeError("Synthetic matrix generation failed")
    return output


if __name__ == "__main__":
    print(generate(sys.argv[1]))
