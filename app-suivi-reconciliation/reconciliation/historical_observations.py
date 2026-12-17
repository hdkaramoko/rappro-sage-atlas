"""Lecture des observations déjà projetées, sans copie supplémentaire d'inventaire."""

import hashlib
from time import monotonic

from reconciliation_contract import digest

from .history_content import InvalidHistory, logical_payload, resolved_batches

SOURCE_FIELDS = (
    "id",
    "campaign_id",
    "business_key",
    "project_code",
    "source_id",
    "fiscal_year",
    "data",
    "present",
    "change",
    "differences",
)


def observation_digest(inventory):
    # Versions de décision et clés de contrôle recalculables sont volontairement
    # hors de l'ancre des faits sources ; leur contexte reste dans HistorySource.
    return digest({field: inventory[field] for field in SOURCE_FIELDS})


def finish_manifest(campaign_id, count, hasher):
    body = {
        "version": 1,
        "campaign_id": campaign_id,
        "count": count,
        "observations_sha256": hasher.hexdigest(),
    }
    return {**body, "sha256": digest(body)}


def certification(campaign, *, deadline=None):
    """Ne consulte aucun ancien inventaire ; vérifie les contenus v1/v2 nécessaires."""
    from .history_duplicates import valid_duplicate
    from .history_sources import restore
    from .models import CampaignInventory, HistoryCoverage, HistorySource

    if not campaign.inventory_complete:
        return {"certified": False, "reason": "inventaire_origine_non_complet"}

    coverage = HistoryCoverage.objects.filter(campaign=campaign).first()
    manifest = coverage.observation_manifest if coverage else {}
    if (
        not isinstance(manifest, dict)
        or type(manifest.get("version")) is not int
        or manifest.get("version") != 1
        or manifest.get("campaign_id") != campaign.pk
        or type(manifest.get("count")) is not int
        or manifest.get("count", -1) < 0
        or not isinstance(manifest.get("observations_sha256"), str)
        or len(manifest.get("observations_sha256", "")) != 64
        or digest({k: v for k, v in manifest.items() if k != "sha256"}) != manifest.get("sha256")
        or not coverage.complete
        or manifest.get("count") != coverage.inventory_count
    ):
        return {"certified": False, "reason": "manifest_observations_absent_ou_incoherent"}
    hasher, count = hashlib.sha256(), 0
    try:
        query = HistorySource.objects.filter(campaign=campaign).order_by("inventory_id")
        for records, proofs in resolved_batches(query):
            for record in records:
                if deadline is not None and monotonic() > deadline:
                    raise TimeoutError("Certification des observations interrompue")
                payload = logical_payload(record, proofs)
                inventory = payload["inventory"]
                if (
                    record.project_code != inventory["project_code"]
                    or record.source_id != inventory["source_id"]
                ):
                    raise InvalidHistory("Identité de l'observation incohérente")
                if (payload.get("adjustment") or {}).get("reason") == "DUPLICATE":
                    if not valid_duplicate(
                        proofs.get(payload.get("duplicate_evidence")),
                        restore(CampaignInventory, inventory),
                    ):
                        raise InvalidHistory("Témoins de doublon incohérents")
                if not {a["entry_id"] for a in payload.get("allocations", [])}.issubset(
                    {int(pk) for pk in payload.get("sage", {})}
                ):
                    raise InvalidHistory("Affectations historiques incomplètes")
                hasher.update(bytes.fromhex(observation_digest(inventory)))
                count += 1
    except (InvalidHistory, KeyError, TypeError, ValueError, AttributeError):
        return {"certified": False, "reason": "contenu_historique_absent_ou_incoherent"}
    if count != manifest["count"] or hasher.hexdigest() != manifest["observations_sha256"]:
        return {"certified": False, "reason": "ensemble_observations_incomplet_ou_modifie"}
    return {"certified": True, "count": count, "manifest_sha256": manifest["sha256"]}
