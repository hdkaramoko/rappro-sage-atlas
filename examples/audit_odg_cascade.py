"""Rejeu du code de production ODG sur un JSONL, en lecture seule et sans base.

python -m examples.audit_odg_cascade data/outputs/campagne_15112026.jsonl
"""

import argparse
from collections import Counter
import json
from pathlib import Path
from time import perf_counter

from reconciliation_contract import control_identity, digest
from reconciliation_contract.odg import atlas_id, group_result, is_odg, match_odg
from reconciliation_contract.ods_party import party_scope


FIELDS = {"Code projet": "project_code", "Année": "fiscal_year", "Id": "source_id",
          "Statut BAP": "bap_status", "Total charges SAGE (€)": "total_sage_charges",
          "Total charges projet (€)": "total_project_charges", "N° pièce SAGE": "sage_document_number",
          "Date comptable": "accounting_date", "Code tiers SAGE": "sage_third_party_code",
          "Libellé SAGE": "sage_label", "Libellé ATLAS": "atlas_label", "Devise": "currency"}


def audit(path):
    started = perf_counter()
    atlas, records, shared_keys = [], [], set()
    enabled = False
    for line in Path(path).open(encoding="utf-8"):
        row = json.loads(line)
        if row.get("type") == "campaign":
            enabled = row.get("ods_party_policy") == "missing-equivalent-v1"
        elif row.get("type") == "inventory":
            a = {target: row["atlas"].get(source) for source, target in FIELDS.items()}
            if a["bap_status"] == "Comptabilisé" and is_odg(a):
                atlas.append(a)
            else:
                with party_scope(enabled):
                    shared_keys.add(digest(control_identity(a)))
        elif row.get("type") == "sage_inventory":
            data = row["data"]
            if is_odg(data["entry"], sage=True):
                records.append(data)
            else:
                shared_keys.add(data["control_key"])
    with party_scope(enabled):
        protected = {atlas_id(a) for a in atlas if digest(control_identity(a)) in shared_keys}
    reserved = {r["entry"]["ref"] for r in records if r["control_key"] in shared_keys}
    result = match_odg(atlas, records, protected_ids=protected, reserved_refs=reserved)
    by_a = {atlas_id(a): a for a in atlas}
    by_s = {r["entry"]["ref"]: r for r in records}
    failures = Counter()
    for group in result["matches"]:
        data = group_result(group, [by_a[tuple(i)] for i in group["atlas_ids"]],
                            [by_s[ref] for ref in group["sage_refs"]])
        if not data["auto_validated"] or data["state"] != "EQUILIBRE":
            failures.update(data["reasons"])
    ids = [tuple(i) for g in result["matches"] for i in g["atlas_ids"]]
    refs = [ref for g in result["matches"] for ref in g["sage_refs"]]
    assert len(ids) == len(set(ids)) and len(refs) == len(set(refs)), "Double affectation"
    return {"policy": result["policy"], "atlas_count": len(atlas), "sage_count": len(records),
            "stages": result["stages"], "matched": len(ids), "unmatched": len(result["unmatched"]),
            "protected": len(protected), "groups": len(result["matches"]), "consumed_sage": len(refs),
            "validation_failures": dict(failures), "seconds": round(perf_counter() - started, 3)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = audit(args.source)
    content = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(content + "\n", encoding="utf-8")
    print(content)
    if result["validation_failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
