"""Écriture du contrat JDD complet ; aucune dépendance aux modèles ou à HTTP."""

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from tempfile import NamedTemporaryFile, TemporaryFile

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from reconciliation_contract.corrected_jdd import (
    DATE_COLUMNS,
    DATETIME_COLUMNS,
    HEADERS,
    MAX_DATA_ROWS,
    MONETARY_COLUMNS,
    NUMBER_COLUMNS,
    SHEET_NAME,
    IncompleteJdd,
    typed_row,
)


class _CheckedFile:
    """Contrôles pendant la compression, sans changer le contenu du ZIP."""

    def __init__(self, stream, check):
        self.stream, self.check = stream, check

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def write(self, data):
        self.check()
        return self.stream.write(data)


def write_corrected_jdd(
    rows,
    *,
    row_count,
    check=lambda: None,
    named_temporary=False,
    progress=lambda processed, total, phase: None,
):
    """Retourne un temporaire privé finalisé et positionné au début.

    Le nombre doit être obtenu sur la même photographie que les lignes.
    La limite et le nombre exact sont vérifiés, sans découpe ni troncature.
    Tout échec ferme les ressources ; l'appelant ferme le résultat après usage.
    """
    if type(row_count) is not int or row_count < 0 or row_count > MAX_DATA_ROWS:
        raise IncompleteJdd("Limite Excel dépassée ou volume invalide : réduire le périmètre.")
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet(SHEET_NAME)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:AE{row_count + 1}"
    for index, header in enumerate(HEADERS, 1):
        sheet.column_dimensions[get_column_letter(index)].width = min(45, max(16, len(header) + 2))
    header_cells = []
    for header in HEADERS:
        cell = WriteOnlyCell(sheet, header)
        cell.font = Font(bold=True)
        header_cells.append(cell)
    sheet.append(header_cells)
    output = (
        NamedTemporaryFile(mode="w+b", prefix="xlsx-")
        if named_temporary
        else TemporaryFile(mode="w+b")
    )
    try:
        count = 0
        for source in rows:
            check()
            count += 1
            if count > row_count:
                raise IncompleteJdd("Le volume a changé pendant la génération ; relancer l'export.")
            cells = []
            for header, value in zip(HEADERS, typed_row(source), strict=True):
                if isinstance(value, datetime) and value.microsecond % 1000:
                    raise IncompleteJdd(
                        "Précision temporelle incompatible avec Excel : millisecondes requises."
                    )
                if isinstance(value, Decimal):
                    if header in MONETARY_COLUMNS:
                        try:
                            with localcontext() as context:
                                # Assez de chiffres pour les valeurs représentables,
                                # sans allocation excessive pour un exposant aberrant.
                                context.prec = max(28, min(312, value.adjusted() + 4))
                                value = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                        except InvalidOperation as exc:
                            raise IncompleteJdd(
                                f"Précision incompatible avec un nombre Excel pour {header}."
                            ) from exc
                    # Excel garantit quinze chiffres significatifs. Refuser une
                    # perte de précision au lieu de changer un montant en texte.
                    digits = "".join(str(digit) for digit in value.as_tuple().digits).rstrip("0")
                    if len(digits) > 15 or value and not -307 <= value.adjusted() <= 307:
                        raise IncompleteJdd(
                            f"Précision incompatible avec un nombre Excel pour {header}."
                        )
                cell = WriteOnlyCell(sheet, value)
                if isinstance(value, str):
                    # Même =, +, -, @ ou une URL restent du texte littéral.
                    cell.data_type = "s"
                    cell.number_format = "@"
                elif header in DATE_COLUMNS:
                    cell.number_format = (
                        "dd/mm/yyyy hh:mm:ss.000" if isinstance(value, datetime) else "dd/mm/yyyy"
                    )
                elif header in DATETIME_COLUMNS:
                    cell.number_format = "dd/mm/yyyy hh:mm:ss"
                elif header in MONETARY_COLUMNS:
                    cell.number_format = "0.00"
                elif header in NUMBER_COLUMNS:
                    cell.number_format = "0.00####"
                cells.append(cell)
            sheet.append(cells)
            progress(count, row_count, "WRITING")
        if count != row_count:
            raise IncompleteJdd("Le volume a changé pendant la génération ; relancer l'export.")
        check()
        progress(count, row_count, "FINALIZING")
        workbook.save(_CheckedFile(output, check) if named_temporary else output)
        check()
        output.seek(0)
        return output
    except BaseException:
        output.close()
        raise
    finally:
        # openpyxl conserve un XML temporaire par feuille en mode write_only.
        if not sheet.closed:
            sheet.close()
        writer = sheet._writer
        if writer is not None:
            from pathlib import Path

            if Path(writer.out).exists():
                writer.cleanup()
        workbook.close()
