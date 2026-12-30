"""Contexte opérateur dans le message réellement émis par le formateur courant."""
import json


def log_blocked(logger, error, *, campaign_id, job_id=None):
    payload = {
        "job": str(job_id) if job_id is not None else "synchronous",
        "campaign": campaign_id, "project": error.project,
        "source_id": error.source_id, "observation": error.observation,
        "generated_line": error.generated_line_id,
        "code": error.code, "reason": str(error),
        "reference": str(error.retained) if error.retained is not None else None,
        "assigned": str(error.assigned) if error.assigned is not None else None,
    }
    logger.error("export_reconstruction_blocked %s", json.dumps(payload, ensure_ascii=False))
