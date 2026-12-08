"""Jeu synthétique : réservation de S1 en R1 et recours S2 en R2."""

from pathlib import Path
import sys

import pandas as pd

from reconciliation.exporters.review import export_review_bundle
from reconciliation.matching import match_reconciliations
from reconciliation.multiples import build_controls
from reconciliation.transformations.atlas import transform_atlas
from reconciliation.transformations.sage import transform_sage


def generate(folder, *, automatic=False, shared=False, ambiguous=False):
    raw = {"Code projet": "P", "Année": 2026, "Id": "A", "Statut BAP": "Comptabilisé",
           "Code tiers SAGE": "T", "Nom du tiers": "SOCIETE", "Libellé SAGE": "Prioritaire", "Libellé ATLAS": "",
           "Total charges projet (€)": 100.0, "Total charges SAGE (€)": 100.0,
           "N° pièce SAGE": "ODG001", "Date comptable": pd.Timestamp("2026-01-01"), "N° BAP (SAGE)": "", "Devise": "EUR"}
    if ambiguous:
        raw["N° pièce SAGE"] = "ODG-ABSENT"
    other = {**raw, "Id": "H", "N° pièce SAGE": "ODS-HUMAIN", "Code tiers SAGE": "H",
             "Libellé SAGE": "Humain"}
    if shared:
        other.update({"Code tiers SAGE": "T", "Libellé SAGE": "Prioritaire"})
    if automatic:
        other.update({"Statut BAP": "Envoyé SAGE", "Code tiers SAGE": "NAT", "Libellé ATLAS": "Prioritaire",
                      "Libellé SAGE": "Prioritaire",
                      "N° BAP (SAGE)": "B1", "N° pièce SAGE": "", "Date comptable": None, "Total charges SAGE (€)": None})
    sage = []
    for line, document, label in [("1", "ODG009", "Prioritaire"), ("2", "ODG001", "Recours")]:
        if ambiguous:
            label = "Prioritaire"
        sage.append({"Projet": "P", "Numéro pièce": document, "Date comptable": pd.Timestamp("2026-01-01"),
                     "Journal": "ODG", "N° de ligne comptable": line, "N° de ligne Analytique": "1",
                     "Charges (Dépenses)": 100.0, "Code Tiers - Tiers doc Orig": "NAT" if line == "1" else "T",
                     "Nom du Tiers": "SOCIETE",
                     "Libellé pièce": label, "Référence": "B" + line, "Devise": "EUR"})
    a, s = transform_atlas(pd.DataFrame([raw, other])), transform_sage(pd.DataFrame(sage))
    result = match_reconciliations(a, s)
    return export_review_bundle(a, s, result, Path(folder) / "odg-plan.jsonl", year=2026,
        controls=build_controls(a, s, result, excluded_prefixes=[]), include_sage_inventory=True, excluded_prefixes=[])


if __name__ == "__main__":
    print(generate(sys.argv[1], automatic="--automatic" in sys.argv, shared="--shared" in sys.argv,
                   ambiguous="--ambiguous" in sys.argv))
