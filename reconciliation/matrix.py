"""Read the authoritative Excel once, before publishing any standard JSONL."""

import logging
import re
from pathlib import Path

from openpyxl import load_workbook

from reconciliation.loaders.common import LoaderError
from reconciliation_contract.matrix import normalize_code

logger = logging.getLogger(__name__)


def read_matrix(path, *, sheet=None, column="Code projet"):
    """Return sorted unique codes; refuse ambiguous or unusable input explicitly."""
    try:
        book = load_workbook(Path(path), read_only=True, data_only=False)
        try:
            page = book[sheet] if sheet is not None else book.worksheets[0]
            rows = page.iter_rows()
            header = next(rows, ())
            positions = [i for i, cell in enumerate(header) if cell.value == column]
            if len(positions) != 1:
                raise ValueError(
                    f"colonne « {column} » absente ou ambiguë dans « {page.title} »"
                )
            codes, duplicates = set(), set()
            for number, row in enumerate(rows, 2):
                cell = row[positions[0]]
                value = cell.value
                if value is None or isinstance(value, str) and not value.strip():
                    continue
                if cell.data_type == "f":
                    raise ValueError(
                        f"formule ligne {number} : fournir un code texte explicite"
                    )
                if type(value) in (int, float) and value == int(value):
                    value = (
                        str(int(value)).zfill(len(cell.number_format))
                        if re.fullmatch(r"0+", cell.number_format)
                        else str(int(value))
                    )
                code = normalize_code(value)
                if not code:
                    raise ValueError(
                        f"code inexploitable ligne {number} : fournir un code texte de 100 caractères maximum"
                    )
                if code in codes:
                    duplicates.add(code)
                codes.add(code)
            if not codes:
                raise ValueError("aucun code exploitable")
            if duplicates:
                logger.warning(
                    "Codes Matrice dupliqués (dédupliqués) : %s",
                    ", ".join(sorted(duplicates)),
                )
            return sorted(codes)
        finally:
            book.close()
    except Exception as exc:
        raise LoaderError(
            f"Référentiel Matrice {path} : {exc}. Fournir un classeur lisible, une feuille existante et une colonne unique « {column} » non vide."
        ) from exc


def report_matrix(codes, atlas, sage):
    present = {
        code
        for frame in (atlas, sage)
        for value in frame["project_code"]
        if (code := normalize_code(value))
    }
    missing = set(codes) - present
    if missing:
        logger.warning(
            "Codes Matrice absents d'Atlas et SAGE : %s", ", ".join(sorted(missing))
        )
    if present and not present.intersection(codes):
        logger.warning(
            "AUCUN code Matrice ne correspond aux sources renseignées : vérifier le référentiel et les codes complets"
        )
