"""Complément descriptif B, indépendant des décisions et des signatures métier."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from .corrected_jdd import DATE_COLUMNS, DATETIME_COLUMNS, HEADERS, NUMBER_COLUMNS

POLICY = "jdd-source-b-v1"
FIELD = "jdd_source"
RAW_COLUMN = "_jdd_source_raw"
CANONICAL = dict(
    zip(
        (HEADERS[i] for i in (0, 1, 7, 8, 11, 12, 13, 14, 16, 17, 21, 25, 30)),
        (
            "project_code",
            "fiscal_year",
            "sage_label",
            "sage_third_party_code",
            "display_bap",
            "bap_status",
            "accounting_date",
            "sage_document_number",
            "total_project_charges",
            "total_sage_charges",
            "rebillable_amount",
            "planned_unit_price",
            "source_id",
        ),
        strict=True,
    )
)
MISSING = frozenset(HEADERS) - CANONICAL.keys()


def encode(column, value):
    """Encode la valeur source sans arrondir ; conserve le type natif de l'Id/MBO."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"Booléen invalide : {column}")
    if column in NUMBER_COLUMNS or column == "Année":
        number = Decimal(
            str(value)
            .replace("\u00a0", "")
            .replace("\u202f", "")
            .replace(" ", "")
            .replace(",", ".")
        )
        if not number.is_finite() or (
            column == "Année" and (number != int(number) or not 2000 <= number <= 2200)
        ):
            raise ValueError(f"Nombre invalide : {column}")
        return {"type": "number", "value": str(number)}
    if column in DATE_COLUMNS | DATETIME_COLUMNS:
        if not isinstance(value, (date, datetime)):
            value = datetime.fromisoformat(str(value))
        if isinstance(value, datetime) and value.tzinfo is not None:
            raise ValueError("Date source avec fuseau")
        return {
            "type": "datetime" if isinstance(value, datetime) else "date",
            "value": value.isoformat(),
        }
    if isinstance(value, (int, float, Decimal)):
        number = Decimal(str(value))
        if not number.is_finite():
            raise ValueError("Nombre non fini")
        return {"type": "number", "value": str(value)}
    if not isinstance(value, str):
        raise ValueError(f"Type source invalide : {column}")
    return {"type": "text", "value": value}


def decode(value):
    if value is None:
        return None
    if (
        not isinstance(value, dict)
        or set(value) != {"type", "value"}
        or not isinstance(value["value"], str)
    ):
        raise ValueError("Valeur descriptive mal formée")
    kind, raw = value["type"], value["value"]
    if kind == "text":
        return raw
    if kind == "number":
        number = Decimal(raw)
        if not number.is_finite():
            raise ValueError("Nombre non fini")
        return number
    if kind == "datetime":
        return datetime.fromisoformat(raw)
    if kind == "date":
        return date.fromisoformat(raw)
    raise ValueError("Type descriptif inconnu")


def manifest(columns, *, conflicting_ids=0):
    available = [h for h in HEADERS if h in columns]
    return {
        "version": POLICY,
        "available": available,
        "unavailable": [h for h in HEADERS if h not in available],
        "identity_conflicts": conflicting_ids,
        "conflict_scope": "unknown" if conflicting_ids else "none",
    }


def validate_manifest(header):
    value = header.get(FIELD)
    if value is None and FIELD not in header:
        return None
    if not isinstance(value, dict) or set(value) != {
        "version",
        "available",
        "unavailable",
        "identity_conflicts",
        "conflict_scope",
    }:
        raise ValueError("Manifeste JDD invalide")
    if value["version"] != POLICY or header.get("schema_version") != 3:
        raise ValueError("Version descriptive JDD non prise en charge")
    available = value["available"]
    if not isinstance(available, list) or any(h not in HEADERS for h in available):
        raise ValueError("Colonnes JDD invalides")
    conflicts = value["identity_conflicts"]
    if (
        type(conflicts) is not int
        or conflicts < 0
        or value != manifest(available, conflicting_ids=conflicts)
    ):
        raise ValueError("Disponibilité JDD incohérente")
    if not {HEADERS[0], HEADERS[1], HEADERS[30]}.issubset(available):
        raise ValueError("Identité source JDD absente")
    return value


def canonical_value(column, data):
    """Projection des 13 champs réellement transportés, sans inventer une clé absente."""
    return encode(column, data[CANONICAL[column]])


def complement(source, data, availability):
    values = {}
    for column in availability["available"]:
        value = source[column]
        if (
            column in MISSING
            or CANONICAL[column] not in data
            or not equivalent(value, canonical_value(column, data))
        ):
            values[column] = value
    return {
        "version": POLICY,
        "identity": [data["project_code"], data["fiscal_year"], data["source_id"]],
        "values": values,
    }


def equivalent(left, right):
    return left == right or (
        isinstance(left, dict)
        and isinstance(right, dict)
        and left["type"] == right["type"] == "number"
        and decode(left) == decode(right)
    )


def inventory_projection(raw):
    """Projection du contrat actuel pour choisir uniquement les exceptions B."""
    data = {field: raw[column] for column, field in CANONICAL.items() if column in raw}
    # L'inventaire historique utilise l'alias pluriel, pas l'en-tête Excel.
    if "Montant refacturables" in raw:
        data["rebillable_amount"] = raw["Montant refacturables"]
    for field in (
        "project_code",
        "source_id",
        "bap_status",
        "sage_document_number",
        "display_bap",
    ):
        if field in data:
            data[field] = str(data[field] or "").strip()
    if "project_code" in data:
        data["project_code"] = data["project_code"].upper()
    if "fiscal_year" in data:
        data["fiscal_year"] = int(data["fiscal_year"])
    for field in ("total_project_charges", "total_sage_charges"):
        if data.get(field) not in (None, ""):
            data[field] = str(Decimal(str(data[field])).quantize(Decimal("0.01")))
    if data.get("accounting_date"):
        data["accounting_date"] = str(data["accounting_date"])[:10]
    return data


def validate_complement(value, data, availability):
    """Refuse une perte sur contrat enrichi, une greffe d'identité ou une version inconnue."""
    if availability is None:
        if value is not None:
            raise ValueError("Complément JDD sans manifeste")
        return {}
    if (
        not isinstance(value, dict)
        or set(value) != {"version", "identity", "values"}
        or value["version"] != POLICY
    ):
        raise ValueError("Complément JDD absent ou invalide")
    if value["identity"] != [
        data["project_code"],
        data["fiscal_year"],
        data["source_id"],
    ]:
        raise ValueError("Complément JDD d'une autre observation")
    values = value["values"]
    if not isinstance(values, dict) or not set(values).issubset(availability["available"]):
        raise ValueError("Colonnes descriptives inattendues")
    if not (MISSING & set(availability["available"])).issubset(values):
        raise ValueError("Colonnes descriptives perdues")
    try:
        for column, encoded in values.items():
            decoded = decode(encoded)
            # encode vérifie le domaine de la colonne, y compris dates et nombres.
            if encoded is not None:
                actual_type = encode(column, decoded)["type"]
                # Le loader historique conserve en texte les dates refusées par pandas.
                legacy_date_text = (
                    column in DATE_COLUMNS | DATETIME_COLUMNS
                    and encoded["type"] == "text"
                    and actual_type in {"date", "datetime"}
                )
                if actual_type != encoded["type"] and not legacy_date_text:
                    raise ValueError(
                        f"Type descriptif incohérent : ID Atlas={data.get('source_id')!r}, "
                        f"colonne={column!r}, type reçu={encoded['type']!r}, "
                        f"type réencodé={actual_type!r}"
                    )
        for column in set(availability["available"]) - values.keys():
            canonical_value(column, data)
        for column, expected in (
            (HEADERS[0], data["project_code"]),
            (HEADERS[1], data["fiscal_year"]),
            (HEADERS[30], data["source_id"]),
        ):
            if column in values:
                actual = decode(values[column])
                normalized = str(actual).strip()
                if column == HEADERS[0]:
                    normalized = normalized.upper()
                if column == HEADERS[1]:
                    normalized = str(int(actual))
                if normalized != str(expected):
                    raise ValueError("Identité source contradictoire")
    except (KeyError, TypeError, InvalidOperation, OverflowError) as exc:
        raise ValueError("Valeur descriptive invalide") from exc
    return value


def read_source(data, stored, header):
    """API 4B : valeurs typées connues + colonnes indisponibles, jamais de faux blancs."""
    availability = validate_manifest(header)
    if (availability and availability["identity_conflicts"]) or header.get("load_quality", {}).get(
        "atlas", {}
    ).get("conflicting_ids", 0):
        raise ValueError("Conflits d'Id en amont : périmètre inconnu, export bloqué")
    if availability:
        validate_complement(stored, data, availability)
        values = {
            column: decode(
                stored["values"].get(
                    column,
                    canonical_value(column, data)
                    if column in CANONICAL and CANONICAL[column] in data
                    else None,
                )
            )
            for column in availability["available"]
        }
    else:
        if stored:
            raise ValueError("Complément sans manifeste")
        values = {
            column: decode(canonical_value(column, data))
            for column, field in CANONICAL.items()
            if field in data
        }
    return values, tuple(column for column in HEADERS if column not in values)
