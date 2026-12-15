"""Campaign-local priority list, independent of financial identities and history."""

import json

POLICY = "project-matrix-v1"
POLICY_FIELD = "matrix_policy"
LIST_FIELD = "matrix_projects"


def normalize_code(value):
    """Use the canonical source convention without removing significant characters."""
    if not isinstance(value, str):
        return ""
    code = value.replace("\u00a0", " ").replace("\u202f", " ").strip().upper()
    if not code or len(code) > 100 or any(ord(char) < 32 for char in code):
        return ""
    return code


def validate_matrix(header):
    """None means legacy; a declared list must be nonempty, canonical and unique."""
    if POLICY_FIELD not in header and LIST_FIELD not in header:
        return None
    rows = header.get(LIST_FIELD)
    if header.get(POLICY_FIELD) != POLICY or header.get("schema_version") != 3:
        raise ValueError(
            "Contrat Matrice invalide : politique project-matrix-v1 et format v3 requis"
        )
    if not isinstance(rows, list) or not rows:
        raise ValueError(
            "Liste Matrice absente, invalide ou vide : régénérez le JSONL avec le référentiel complet"
        )
    if any(
        not isinstance(code, str)
        or not normalize_code(code)
        or normalize_code(code) != code
        for code in rows
    ):
        raise ValueError("Code Matrice invalide : codes complets normalisés requis")
    if rows != sorted(set(rows)):
        raise ValueError("Liste Matrice dupliquée ou non triée : régénérez le JSONL")
    return rows


def unique_fields(pairs):
    """Reject repeated priority declarations even inside one JSON object."""
    result = {}
    for key, value in pairs:
        if key in (POLICY_FIELD, LIST_FIELD) and key in result:
            raise ValueError("Déclaration Matrice dupliquée")
        result[key] = value
    return result


def load_header(line):
    return json.loads(line, object_pairs_hook=unique_fields)
