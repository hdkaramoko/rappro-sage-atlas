"""Reçu authentifié par un vérificateur de restauration séparé et une clé externe."""

import hashlib
import hmac
import json
import time
from pathlib import Path

from django.conf import settings

from .retention_plan import canonical


def key_bytes(filename):
    path = Path(filename).resolve(strict=True)
    if path.is_relative_to(Path(settings.BASE_DIR).parent.resolve()):
        raise ValueError("La clé de confiance doit être détenue hors du dépôt")
    value = path.read_bytes()
    if not 32 <= len(value) <= 128:
        raise ValueError("Clé de confiance invalide")
    return value


def file_sha256(filename):
    if str(filename).startswith(("\\\\", "//")) or "://" in str(filename):
        raise ValueError("Fichier local requis")
    with Path(filename).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_receipt(filename, plan):
    if str(filename).startswith(("\\\\", "//")) or "://" in str(filename):
        raise ValueError("Reçu local requis")
    with Path(filename).open("rb") as stream:
        raw = stream.read(131073)
    if len(raw) > 131072:
        raise ValueError("Reçu trop volumineux")
    receipt = json.loads(raw)
    body = receipt["body"]
    signature = hmac.new(
        key_bytes(settings.CAMPAIGN_RETENTION_RECEIPT_KEY_FILE), canonical(body), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(signature, receipt["signature"]):
        raise ValueError("Reçu non authentifié")
    expected = {
        "version": 2,
        "campaign_id": plan["selected_campaign_id"],
        "source_target_sha256": plan["target"]["identity_sha256"],
        "source_revision_sha256": plan["data_revision_sha256"],
        "source_plan_sha256": plan["plan_sha256"],
        "code_revision_sha256": plan["code_revision_sha256"],
    }
    if any(body.get(k) != v for k, v in expected.items()):
        raise ValueError("Reçu d'une autre cible, campagne, révision ou version")
    if not 0 <= time.time() - body["verified_epoch"] <= 86400:
        raise ValueError("Reçu expiré ou date future")
    if (
        body["restored_target_sha256"] == body["source_target_sha256"]
        or not body["tables_equal"]
        or not body["constraints_equal"]
    ):
        raise ValueError("Restauration isolée non vérifiée")
    if file_sha256(body["dump_file"]) != body["dump_sha256"]:
        raise ValueError("Sauvegarde externe absente ou altérée")
    return hashlib.sha256(canonical(receipt)).hexdigest()
