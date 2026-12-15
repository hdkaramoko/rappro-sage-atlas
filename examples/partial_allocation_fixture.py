"""Reproduction réduite du cas BAP réel, sans lecture des bases métier."""

import sys
from pathlib import Path

import pandas as pd

from reconciliation.main import main


def generate(folder):
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=True)
    atlas = [
        {
            "Id": identifier,
            "Code projet": "24PSE0C186",
            "Année": 2026,
            "Statut BAP": "Envoyé SAGE",
            "Code tiers SAGE": "RW_CENTRE_FIAT",
            "Libellé ATLAS": f"CONF PACK_FRMZ NEED ASSM {part}",
            "N° BAP (SAGE)": "BAPETR260604089",
            "Total charges projet (€)": amount,
            "Devise": "RWF - Franc Rwandais",
        }
        for identifier, amount, part in [
            ("1762615", "629.9999", "40%"),
            ("1762614", "944.9999", "60%"),
        ]
    ]
    sage = [
        {
            "Projet": "24PSE0C186",
            "Numéro pièce": "RWF0126060161",
            "Date comptable": "24/06/2026",
            "Journal": "ACHRW",
            "N° de ligne comptable": "2",
            "N° de ligne Analytique": "1",
            "Charges (Dépenses)": "1575",
            "Code Tiers - Tiers doc Orig": "NGO_RW",
            "Libellé pièce": "CONFERENCE PACK_FRMZ NEED ASSM",
            "Référence": "BAPETR260604089",
            "Document Origine": "INV 6214",
            "Devise": "RWF",
        }
    ]
    pd.DataFrame(atlas).to_excel(root / "atlas.xlsx", index=False)
    pd.DataFrame({"Code projet": sorted({row["Code projet"] for row in atlas})}).to_excel(root / "matrix.xlsx", index=False)
    pd.DataFrame(sage).to_csv(root / "sage.csv", index=False, sep=";")
    return main(
        [
            "--atlas",
            str(root / "atlas.xlsx"),
            "--sage",
            str(root / "sage.csv"),
            "--year",
            "2026",
            "--review-output",
            str(root / "campaign.jsonl"),
            "--matrix-projects", str(root / "matrix.xlsx"),
        ]
    )


if __name__ == "__main__":
    raise SystemExit(generate(sys.argv[1]))
