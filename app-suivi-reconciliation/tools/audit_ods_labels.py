"""Quick read-only ODS label simulation; never imports Django or writes the DB."""

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from rapidfuzz.fuzz import ratio
from reconciliation_contract import atlas_control_label, control_identity, label, money, text
from reconciliation_contract.ods_party import party_scope
from reconciliation_contract.sage_inventory import consolidate

REF = re.compile(r"\b[A-Z]{2,6}\d{6,}\b", re.I)


def refs(value):
    return set(REF.findall(value.upper()))


def repaired(value):
    for encoding in ("cp1252", "latin1"):
        try:
            candidate = value.encode(encoding).decode("utf-8")
            if candidate != value:
                return label(candidate)
        except (UnicodeError, LookupError):
            pass
    return label(value)


def wildcard(a, b):
    if "\ufffd" not in a + b:
        return False
    # One unknown character must replace exactly one character. No deletion of
    # words or references; at least 90% of characters must remain known.
    if len(a) != len(b) or not a or max(a.count("\ufffd"), b.count("\ufffd")) / len(a) > 0.1:
        return False
    return all(x == y or "\ufffd" in (x, y) for x, y in zip(a, b, strict=True))


def run(db):
    con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only=ON")
    campaign = con.execute(
        "SELECT id,name,metadata FROM reconciliation_campaign WHERE published=1 "
        "ORDER BY id DESC LIMIT 1"
    ).fetchone()
    cid = campaign["id"]
    metadata = json.loads(campaign["metadata"])
    controls = {}
    for row in con.execute(
        "SELECT key,data,current_data FROM reconciliation_campaignglobalcontrol "
        "WHERE campaign_id=?",
        (cid,),
    ):
        data = json.loads(row["current_data"] or row["data"])
        if data.get("identity", {}).get("strategy") == "ODS_ODG_BY_GROUP":
            controls[row["key"]] = data
    reserved = {
        row[0]
        for row in con.execute(
            "SELECT a.entry_id FROM reconciliation_manualallocation a JOIN "
            "reconciliation_campaignsageentry e ON e.id=a.entry_id WHERE a.active=1 "
            "AND e.campaign_id=?",
            (cid,),
        )
    }
    linked = {
        row[0]
        for row in con.execute(
            "SELECT m.inventory_id FROM reconciliation_manualreconciliation m JOIN "
            "reconciliation_campaigninventory i ON i.id=m.inventory_id WHERE "
            "m.active=1 AND i.campaign_id=?",
            (cid,),
        )
    }
    # Conservatively exclude every persisted validated contribution reference,
    # including stale reservations, rather than overstate available capacity.
    reserved_refs = set()
    for row in con.execute(
        "SELECT c.entries FROM reconciliation_controlcontribution c JOIN "
        "reconciliation_multiplecontrol m ON m.id=c.control_id JOIN "
        "reconciliation_linereview l ON l.id=c.line_id WHERE m.campaign_id=? AND "
        "l.state='VALIDATED'",
        (cid,),
    ):
        reserved_refs.update(json.loads(row[0]))
    atlas = defaultdict(list)
    counts = Counter()
    for row in con.execute(
        "SELECT id,control_key,data FROM reconciliation_campaigninventory WHERE "
        "campaign_id=? AND present=1",
        (cid,),
    ):
        source = json.loads(row["data"])
        if not text(source.get("sage_document_number")).upper().startswith("ODS"):
            continue
        counts["atlas_ods_total"] += 1
        data = controls.get(row["control_key"], {})
        if row["id"] in linked or data.get("accounted_state") == "EQUILIBRE":
            counts["already_accounted"] += 1
            continue
        counts["atlas_unmatched"] += 1
        if source.get("bap_status") != "Comptabilis\u00e9":
            counts["excluded_status"] += 1
            continue
        atlas[row["control_key"]].append(source)
    sage = defaultdict(list)
    for row in con.execute(
        "SELECT id,control_key,entry_ref,data,eligible FROM "
        "reconciliation_campaignsageentry WHERE campaign_id=? AND document LIKE "
        "'ODS%'",
        (cid,),
    ):
        source = json.loads(row["data"])["entry"]
        counts["sage_ods_entries"] += 1
        data = controls.get(row["control_key"], {})
        if (
            row["id"] in reserved
            or row["entry_ref"] in reserved_refs
            or not row["eligible"]
            or not source.get("identity_complete")
            or data.get("confirmed_allocations")
            or money(data.get("accounted_total")) not in (None, Decimal(0))
        ):
            continue
        sage[row["control_key"]].append(source)

    def group(rows, is_sage):
        first = rows[0]
        values = [money(row.get("amount" if is_sage else "total_sage_charges")) for row in rows]
        if any(value is None for value in values):
            return None
        party = text(first.get("third_party" if is_sage else "sage_third_party_code")).upper()
        if metadata.get("ods_party_policy") == "missing-equivalent-v1" and party in ("", "NA"):
            party = "<ABSENT>"
        raw = first.get("label") if is_sage else atlas_control_label(first)
        return {
            "scope": (first["project_code"], first["fiscal_year"], party),
            "amount": sum(values, Decimal(0)),
            "label": label(raw),
            "raw": raw or "",
            "docs": sorted(
                {row.get("document" if is_sage else "sage_document_number") for row in rows}
            ),
            "rows": rows,
        }

    ag = {key: value for key, rows in atlas.items() if (value := group(rows, False))}
    sg = {key: value for key, rows in sage.items() if (value := group(rows, True))}
    # Never simulate only the ODS subset of a collective group or a remaining
    # fragment after reservations. Full effective control membership must agree.
    ag = {
        key: value
        for key, value in ag.items()
        if {(r["project_code"], r["fiscal_year"], r["source_id"]) for r in value["rows"]}
        == {tuple(identity) for identity in controls.get(key, {}).get("atlas_ids", [])}
        and value["amount"] == money(controls.get(key, {}).get("accounted_total"))
    }
    sg = {
        key: value
        for key, value in sg.items()
        if {r["ref"] for r in value["rows"]} == set(controls.get(key, {}).get("sage_refs", []))
        and value["amount"] == money(controls.get(key, {}).get("sage_total"))
    }
    index = defaultdict(list)
    for key, item in sg.items():
        index[item["scope"]].append((key, item))
    scenarios = [
        "normalisation_existante",
        "decodage_reversible",
        "caractere_inconnu",
        "fuzzy_98",
        "fuzzy_95",
        "fuzzy_90",
        "piece_exacte_structuree",
    ]
    pairs = {name: defaultdict(set) for name in scenarios}
    rejected_refs = []
    compared = 0
    for ak, a in ag.items():
        for sk, s in index[a["scope"]]:
            if abs(a["amount"] - s["amount"]) > Decimal("0.01"):
                continue
            compared += 1
            ar, sr = refs(a["raw"]), refs(s["raw"])
            score = ratio(a["label"], s["label"])
            if ar and sr and ar != sr:
                if score >= 90 and len(rejected_refs) < 10:
                    rejected_refs.append({"atlas": a["raw"], "sage": s["raw"], "score": score})
                continue
            matches = {
                "normalisation_existante": a["label"] == s["label"],
                "decodage_reversible": repaired(a["raw"]) == repaired(s["raw"]),
                "caractere_inconnu": a["label"] == s["label"] or wildcard(a["label"], s["label"]),
                "piece_exacte_structuree": a["docs"] == s["docs"],
                **{f"fuzzy_{threshold}": score >= threshold for threshold in (98, 95, 90)},
            }
            for name, match in matches.items():
                if match:
                    pairs[name][ak].add(sk)
    output = {
        "campaign": {
            "id": cid,
            "name": campaign["name"],
            "generated_at": metadata.get("generated_at"),
        },
        "counts": dict(counts),
        "atlas_groups": len(ag),
        "available_sage_groups": len(sg),
        "unmatched_atlas_pieces": len(
            {(a["scope"][0], a["scope"][1], doc) for a in ag.values() for doc in a["docs"]}
        ),
        "structured_pairs_compared": compared,
        "scenarios": {},
        "reference_rejections": rejected_refs,
    }
    previous = set()
    for name in scenarios:
        targets = pairs[name]
        reverse = defaultdict(set)
        for ak, keys in targets.items():
            for sk in keys:
                reverse[sk].add(ak)
        unique = {
            ak
            for ak, keys in targets.items()
            if len(keys) == 1 and len(reverse[next(iter(keys))]) == 1
        }
        details = []
        for ak in sorted(unique):
            a, s = ag[ak], sg[next(iter(targets[ak]))]
            details.append(
                {
                    "atlas_ids": [row["source_id"] for row in a["rows"]],
                    "project": a["scope"][0],
                    "amount": str(a["amount"]),
                    "atlas_docs": a["docs"],
                    "sage_docs": s["docs"],
                    "atlas_label": a["raw"],
                    "sage_label": s["raw"],
                    "score": ratio(a["label"], s["label"]),
                    "same_piece": a["docs"] == s["docs"],
                }
            )
            if name == "caractere_inconnu":
                records = [
                    json.loads(row[0])
                    for row in con.execute(
                        "SELECT data FROM reconciliation_campaignsageentry WHERE campaign_id=? "
                        "AND control_key=?",
                        (cid, next(iter(targets[ak]))),
                    )
                ]
                corrected = [{**row, "sage_label": s["raw"]} for row in a["rows"]]
                with party_scope(metadata.get("ods_party_policy") == "missing-equivalent-v1"):
                    replay = consolidate(
                        control_identity(corrected[0]),
                        corrected,
                        records,
                        [],
                        amount_field=metadata.get("amount_field", "total_sage_charges"),
                        tolerance=metadata.get("tolerance", "0.01"),
                    )
                details[-1]["replay_state"] = replay["state"]
                details[-1]["replay_auto_validated"] = replay["auto_validated"]
        output["scenarios"][name] = {
            "unique_groups": len(unique),
            "lines": sum(len(ag[ak]["rows"]) for ak in unique),
            "pieces": len(
                {
                    (ag[ak]["scope"][0], ag[ak]["scope"][1], doc)
                    for ak in unique
                    for doc in ag[ak]["docs"]
                }
            ),
            "ambiguous_groups": len(targets) - len(unique),
            "without_candidate_groups": len(ag) - len(targets),
            "additional_unique_groups_vs_previous_union": len(unique - previous),
            "ufffd_lines": sum(len(ag[ak]["rows"]) for ak in unique if "\ufffd" in ag[ak]["raw"]),
            "same_piece_lines": sum(
                len(ag[ak]["rows"])
                for ak in unique
                if ag[ak]["docs"] == sg[next(iter(targets[ak]))]["docs"]
            ),
            "details": details,
        }
        previous.update(unique)
    output["example"] = {
        name: [d for d in value["details"] if "1751247" in d["atlas_ids"]]
        for name, value in output["scenarios"].items()
    }
    con.close()
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db", type=Path, default=Path(__file__).resolve().parents[1] / "db.sqlite3"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.db)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                **result,
                "scenarios": {
                    key: {k: v for k, v in data.items() if k != "details"}
                    for key, data in result["scenarios"].items()
                },
                "example": {},
            },
            ensure_ascii=True,
        )
    )
