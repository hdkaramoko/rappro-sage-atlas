"""Formats techniques versionnés ; aucune signature ni décision métier."""

import copy
from itertools import islice

from reconciliation_contract import digest

SAGE_FIELDS = (
    "record_id",
    "entry_ref",
    "project_code",
    "fiscal_year",
    "document",
    "control_key",
    "ods_scope",
    "amount",
    "eligible",
    "data",
)
SAGE_OCCURRENCE = ("id", "campaign_id")


class InvalidHistory(ValueError):
    """Une représentation incomplète doit imposer le repli exact ou le blocage."""


def sage_content(row):
    if set(row) != set(SAGE_FIELDS + SAGE_OCCURRENCE):
        raise InvalidHistory("Schéma SAGE non reconnu ; aucun champ ne peut être écarté")
    return {"format": "sage-content-v1", "row": {key: row[key] for key in SAGE_FIELDS}}


def sage_row(proof, pk, campaign_id):
    if not isinstance(proof, dict):
        raise InvalidHistory("Preuve SAGE non reconnue")
    if proof.get("format") == "sage-content-v1":
        row = proof.get("row")
        if not isinstance(row, dict) or set(row) != set(SAGE_FIELDS):
            raise InvalidHistory("Contenu SAGE incomplet")
        return {"id": pk, "campaign_id": campaign_id, **copy.deepcopy(row)}
    if "format" in proof:
        raise InvalidHistory("Version SAGE inconnue")
    row = proof.get("sage")
    if not isinstance(row, dict) or row.get("id") != pk or row.get("campaign_id") != campaign_id:
        raise InvalidHistory("Occurrence SAGE incohérente")
    return copy.deepcopy(row)


def inventory_content(row):
    return {"format": "atlas-data-v1", "data": row["data"]}


def projection_keys(payload):
    if not isinstance(payload, dict):
        return []
    inventory, sage = payload.get("inventory"), payload.get("sage")
    values = list(sage.values()) if isinstance(sage, dict) else []
    values += [payload.get("duplicate_evidence")]
    values += [inventory.get("data_ref") if isinstance(inventory, dict) else None]
    return [key for key in values if isinstance(key, str)]


def valid_header(record):
    payload = record.payload
    return (
        isinstance(payload, dict)
        and payload.get("version") in (1, 2)
        and isinstance(payload.get("inventory"), dict)
        and isinstance(payload.get("sage"), dict)
        and all(
            isinstance(pk, str) and pk.isdecimal() and isinstance(key, str)
            for pk, key in payload["sage"].items()
        )
        and payload.get("complete")
        and digest({k: v for k, v in payload.items() if k != "sha256"}) == payload.get("sha256")
        and payload.get("inventory", {}).get("business_key") == record.business_key
        and payload.get("inventory", {}).get("campaign_id") == record.campaign_id
        and payload.get("inventory", {}).get("id") == record.inventory_id
    )


def inventory_row(record, proofs):
    if not valid_header(record):
        raise InvalidHistory("Projection incohérente")
    row = copy.deepcopy(record.payload["inventory"])
    if record.payload["version"] == 2:
        key = row.pop("data_ref", None)
        proof = proofs.get(key)
        if (
            "data" in row
            or not isinstance(proof, dict)
            or proof.get("format") != "atlas-data-v1"
            or not isinstance(proof.get("data"), dict)
        ):
            raise InvalidHistory("Contenu Atlas absent ou non reconnu")
        row["data"] = copy.deepcopy(proof["data"])
    elif "data" not in row:
        raise InvalidHistory("Ancienne source Atlas absente")
    return row


def fetch_proofs(keys, using="default"):
    from .models import HistoryEvidence

    keys = iter(set(keys) - {None, ""})
    result = {}
    while batch := list(islice(keys, 500)):
        for key, proof in HistoryEvidence.objects.using(using).in_bulk(batch).items():
            if digest(proof.payload) == key:
                result[key] = proof.payload
    return result


def resolved_batches(query):
    """Dépendances directes seulement ; aucune chaîne entre campagnes."""
    stream = query.iterator(chunk_size=500)
    while records := list(islice(stream, 500)):
        proofs = fetch_proofs(key for record in records for key in projection_keys(record.payload))
        yield records, proofs


def logical_payload(record, proofs):
    payload = copy.deepcopy(record.payload)
    payload["inventory"] = inventory_row(record, proofs)
    for pk, key in payload.get("sage", {}).items():
        if key not in proofs:
            raise InvalidHistory("Preuve SAGE indisponible")
        sage_row(proofs[key], int(pk), record.campaign_id)
    if payload.get("duplicate_evidence") and payload["duplicate_evidence"] not in proofs:
        raise InvalidHistory("Témoins historiques indisponibles")
    return payload
