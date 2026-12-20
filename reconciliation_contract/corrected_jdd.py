"""Contrat de restitution du JDD, indépendant de Django et du format Excel.

La présence d'une clé certifie son transport ; None certifie une cellule source
vide. Une clé absente ne doit jamais être convertie silencieusement en cellule vide.
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

HEADERS = (
    "Code projet",
    "Année",
    "Date début",
    "Date fin",
    "Code ligne budgétaire",
    "Libellé ligne budgetaire",
    "Nom du tiers",
    "Libellé SAGE",
    "Code tiers SAGE",
    "Nature de dépense (SAGE)",
    "Nature de dépense (ATLAS)",
    "N° BAP (SAGE)",
    "Statut BAP",
    "Date comptable",
    "N° pièce SAGE",
    "Pièce comptable justificative",
    "Total charges projet (€)",
    "Total charges SAGE (€)",
    "Ecart comptable",
    "Ecart vérifié",
    "Commentaires sur écart",
    "Montant refacturable (€)",
    "Marge (€)",
    "MBO",
    "Nb unités prévues",
    "Prix unitaire prévu",
    "Commentaires",
    "Date d'import",
    "Modifié par",
    "Modifié le",
    "Id",
)
DATE_COLUMNS = frozenset(("Date début", "Date fin", "Date comptable"))
DATETIME_COLUMNS = frozenset(("Date d'import", "Modifié le"))
NUMBER_COLUMNS = frozenset(
    (
        "Total charges projet (€)",
        "Total charges SAGE (€)",
        "Ecart comptable",
        "Montant refacturable (€)",
        "Marge (€)",
        "Nb unités prévues",
        "Prix unitaire prévu",
    )
)
MAX_DATA_ROWS = 1_048_575
MONETARY_COLUMNS = NUMBER_COLUMNS - {"Nb unités prévues"}
SHEET_NAME = "JDD Retraité"


class IncompleteJdd(ValueError):
    """La restitution ne peut pas être certifiée sans information complémentaire."""


def missing_columns(source):
    """Retourne les colonnes perdues, dans l'ordre du contrat (les vides sont présents)."""
    return tuple(header for header in HEADERS if header not in source)


def typed_row(source):
    """Valide une ligne complète, sans arrondi ni interprétation de décision métier."""
    missing = missing_columns(source)
    if missing:
        raise IncompleteJdd("Colonnes non transportées : " + ", ".join(missing))
    values = []
    for header in HEADERS:
        value = source[header]
        if value is None or value == "":
            values.append(None)
            continue
        try:
            if header in NUMBER_COLUMNS or header == "Année":
                value = Decimal(str(value))
                if not value.is_finite():
                    raise ValueError("nombre non fini")
                if header == "Année":
                    if value != value.to_integral_value() or not 2000 <= value <= 2200:
                        raise ValueError("exercice invalide")
                    value = int(value)
            elif header in DATE_COLUMNS | DATETIME_COLUMNS:
                if not isinstance(value, (datetime, date)):
                    value = datetime.fromisoformat(str(value))
                if isinstance(value, datetime) and value.tzinfo is not None:
                    raise ValueError("date source avec fuseau à arbitrer")
                if (
                    header in DATE_COLUMNS
                    and isinstance(value, datetime)
                    and value.time() == datetime.min.time()
                ):
                    value = value.date()
            else:
                value = str(value)
                if len(value) > 32767:
                    raise ValueError("texte dépassant 32 767 caractères")
        except (ValueError, TypeError, InvalidOperation) as exc:
            raise IncompleteJdd(f"Valeur invalide pour {header} : {exc}") from exc
        values.append(value)
    return tuple(values)
