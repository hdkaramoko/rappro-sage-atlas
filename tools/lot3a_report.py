"""Comparaisons et projections hors ligne ; aucune connexion à une base."""

import json
from collections import Counter
from pathlib import Path

from tools.lot1_import_report import difference_paths
from tools.lot1bis_compare import natural_profile, secondary

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".work_app/lot3a"
HISTORY = {
    "reconciliation.HistoryEvidence",
    "reconciliation.HistorySource",
    "reconciliation.HistoryCoverage",
}
INVENTORIES = {"reconciliation.CampaignInventory", "reconciliation.CampaignSageEntry"}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def business(data):
    return {
        label: [
            {k: v for k, v in row.items() if k != "historical_context"} for row in rows
        ]
        for label, rows in data.items()
        if label not in HISTORY
    }


def compare(reference, candidate):
    before, after = (
        load(reference / "raw-snapshots.json"),
        load(candidate / "raw-snapshots.json"),
    )
    results = {}
    for name in before.keys() & after.keys():
        left, right = business(before[name]), business(after[name])
        results[name] = {
            "raw_differences": difference_paths(left, right),
            "secondary_differences": difference_paths(
                secondary(left), secondary(right)
            ),
            "business_profile_differences": difference_paths(
                natural_profile(left), natural_profile(right)
            ),
        }
    for name in (
        "duplicate-carry",
        "duplicate-return",
        "return-business",
        "odg-business",
    ):
        results[name] = {
            "exact_differences": difference_paths(
                load(reference / f"{name}.json"), load(candidate / f"{name}.json")
            )
        }
    return results


def total(snapshot, labels=None):
    return sum(
        row["total"]
        for label, row in snapshot["relations"].items()
        if labels is None or label in labels
    )


def storage():
    before = load(WORK / "storage-before/physical-storage.json")
    after = load(WORK / "storage-final-after/physical-storage.json")
    before_by_phase = {row["phase"]: row for row in before}
    rows = []
    for row in after:
        phase = row["phase"]
        old = before_by_phase[phase]
        # Le corps des événements anciens existe déjà avant le lot 2 : seul le
        # différentiel physique de leur table compte dans le coût incrémental.
        added = total(row) - total(old)
        history_relations = total(row, HISTORY)
        event_delta = sum(
            row["relations"][label]["total"] - old["relations"][label]["total"]
            for label in (
                "reconciliation.CampaignAction",
                "reconciliation.ReviewEvent",
                "reconciliation.SalaryEvent",
            )
        )
        proof = row["relations"].get("reconciliation.HistoryEvidence", {})
        source = row["relations"].get("reconciliation.HistorySource", {})
        rows.append(
            {
                "phase": phase,
                "before_total": total(old),
                "after_total": total(row),
                "added_total": added,
                "history_tables_total": history_relations,
                "event_tables_delta": event_delta,
                "other_tables_delta": added - history_relations - event_delta,
                "proof_rows": proof.get("rows", 0),
                "source_rows": source.get("rows", 0),
                "review_events": row["events"],
                "actions": row["actions"],
                "auto_current": row["validated_auto"],
                "atlas_distinct": row["atlas_distinct"],
            }
        )
    phases = {row["phase"]: row for row in rows}
    initial = next(row for row in after if row["phase"] == "automatic_1")
    empty = next(row for row in after if row["phase"] == "empty")
    fourth = next(row for row in after if row["phase"] == "automatic_4")
    second = next(row for row in after if row["phase"] == "automatic_2")
    growth = (total(fourth) - total(second)) / 2
    # Les pages/index à vide restent alloués : ne pas les rendre artificiellement
    # supprimables ni les multiplier par le nombre de lignes de la cible.
    inventory_share = (total(fourth, INVENTORIES) - total(empty, INVENTORIES)) / 4
    atlas_share = (
        fourth["relations"]["reconciliation.CampaignInventory"]["total"]
        - empty["relations"]["reconciliation.CampaignInventory"]["total"]
    ) / 4
    sage_share = (
        fourth["relations"]["reconciliation.CampaignSageEntry"]["total"]
        - empty["relations"]["reconciliation.CampaignSageEntry"]["total"]
    ) / 4
    initial_cost = phases["empty"]["added_total"]
    overhead_growth = (
        phases["automatic_4"]["added_total"] - phases["automatic_2"]["added_total"]
    ) / 2
    gain = inventory_share - overhead_growth
    scenario = []
    for updates in (1, 4, 12):
        existing = total(initial) + (updates - 1) * growth
        reduced = existing - (updates - 1) * inventory_share
        scenario.append(
            {
                "campaigns": updates,
                "current_retention_bytes": round(existing),
                "future_hypothesis_bytes": round(reduced),
                "future_with_one_consumer_bytes": round(reduced + inventory_share),
                "publication_peak_bytes": round(reduced + growth),
                "publication_peak_with_one_consumer_bytes": round(
                    reduced + growth + inventory_share
                ),
                "future_jdd_B_current_retention_Mo": 283 * updates,
                "future_jdd_B_reduced_steady_Mo": 283,
                "future_jdd_B_peak_Mo": 566,
                "future_jdd_B_peak_with_consumer_Mo": 849,
            }
        )
    # Hypothèse volontairement explicite : même densité AUTO que la fixture.
    # Ce n'est pas une calibration de la cible ni une capacité garantie.
    atlas_factor, sage_factor = 405338 / 96, 553756 / 96
    scaled_inventory = atlas_share * atlas_factor + sage_share * sage_factor
    scaled_non_inventory_growth = (growth - inventory_share) * atlas_factor
    scaled_initial = (
        total(empty)
        + (total(initial) - total(empty) - inventory_share) * atlas_factor
        + scaled_inventory
    )
    projections = []
    for n in (1, 4, 12):
        steady = scaled_initial + (n - 1) * scaled_non_inventory_growth
        peak = steady + scaled_inventory + scaled_non_inventory_growth
        projections.append(
            {
                "campaigns": n,
                "hypothesis": "densité AUTO 100 %, mêmes largeurs et allocation par ligne que 96 sources synthétiques",
                "current_retention_Go": (
                    scaled_initial
                    + (n - 1) * (scaled_non_inventory_growth + scaled_inventory)
                )
                / 1e9,
                "reduced_Go": steady / 1e9,
                "peak_Go": peak / 1e9,
                "peak_with_consumer_Go": (peak + scaled_inventory) / 1e9,
                "peak_with_JDD_B_Go": peak / 1e9 + 0.566,
                "peak_with_consumer_and_JDD_B_Go": (peak + scaled_inventory) / 1e9
                + 0.849,
            }
        )
    # Mutation/reprise humaines et collectif : delta supplémentaire par rapport
    # au même point de référence, non coût d'une nouvelle campagne complète.
    interventions = []
    for name, previous in (
        ("human_action", "automatic_4"),
        ("human_carry", "human_action"),
        ("collective", "human_carry"),
    ):
        interventions.append(
            {
                "phase": name,
                "incremental_history_bytes": phases[name]["added_total"]
                - phases[previous]["added_total"],
                "additional_review_events": phases[name]["review_events"]
                - phases[previous]["review_events"],
                "additional_actions": phases[name]["actions"]
                - phases[previous]["actions"],
            }
        )
    captured = next(
        iter(load(WORK / "storage-final-after/raw-snapshots.json").values())
    )
    references = Counter()
    for label, records in captured.items():
        for record in records:
            context = record.get("historical_context") or {}
            references.update(
                context[field]
                for field in ("evidence", "duplicate_evidence")
                if context.get(field)
            )
            if label == "reconciliation.HistorySource":
                references.update(record["payload"].get("sage", {}).values())
                if record["payload"].get("duplicate_evidence"):
                    references.update([record["payload"]["duplicate_evidence"]])
    stored_keys = {
        row["key"] for row in captured.get("reconciliation.HistoryEvidence", [])
    }
    before_capture = next(
        iter(load(WORK / "storage-before/raw-snapshots.json").values())
    )
    before_business, after_business = (
        secondary(business(before_capture)),
        secondary(business(captured)),
    )
    raw_parity = difference_paths(before_business, after_business)
    for data in (before_business, after_business):
        # L'ordre SQL des absences n'est pas une identité métier. Aucun
        # événement n'est retrié dans cette comparaison secondaire distincte.
        data["reconciliation.CampaignInventory"] = {
            json.dumps([row["campaign_id"], row["business_key"]]): {
                key: value for key, value in row.items() if key != "id"
            }
            for row in data.get("reconciliation.CampaignInventory", [])
        }
    parity = difference_paths(before_business, after_business)
    write(
        WORK / "measurement-parity.json",
        {"raw_differences": raw_parity, "business_identity_differences": parity},
    )
    return {
        "unit": "octets, Mo=10^6, Go=10^9",
        "paired_phases": rows,
        "final_shared_proofs": {
            "distinct_proofs": len(captured.get("reconciliation.HistoryEvidence", [])),
            "references": sum(references.values()),
            "distinct_referenced": len(references),
            "shared_reference_savings": sum(references.values()) - len(references),
            "maximum_references_per_proof": max(references.values(), default=0),
            "unreferenced_from_contexts_and_sources": len(
                stored_keys - references.keys()
            ),
        },
        "measurement_business_parity_differences": parity,
        "measurement_raw_inventory_order_difference_count": len(raw_parity),
        "initial_schema_added_bytes": initial_cost,
        "unchanged_automatic_increment_per_campaign_bytes": overhead_growth,
        "unchanged_automatic_increment_per_tracked_key_bytes": overhead_growth / 96,
        "inventory_allocated_share_per_campaign_bytes": inventory_share,
        "conditional_net_gain_vs_prehistory_per_campaign_bytes": gain,
        "human_and_collective_increments": interventions,
        "sample_scenarios": scenario,
        "conditional_full_scale": projections,
        "method": "tailles physiques réelles appariées, attribution des inventaires au prorata des lignes ; projection linéaire conditionnelle",
        "uncertainty": "échantillon petit ; granularité pages/index, bloat et largeurs variables ; ni WAL, ni autres apps/cluster, ni occupation cible",
        "no_deletion": True,
        "physical_disk_release": "non mesuré ; pages réutilisables possibles après futur nettoyage, restitution disque non garantie",
    }


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", default="candidate-final")
    parser.add_argument("--reference", default="reference-paired")
    args = parser.parse_args()
    comparisons = compare(WORK / args.reference, WORK / args.candidate)
    measurement = storage()
    budget = load(WORK / "measurement-budget.json")
    # Marge conservatrice pour création/vérification/destruction du conteneur
    # de la première exécution, antérieure à l'imputation automatique du runner.
    allowance = 0 if budget.get("container_preparation_allowance_seconds") else 60
    measurement["budget"] = {
        **budget,
        "extra_preparation_allowance_seconds": allowance,
        "bounded_total_seconds": budget["spent_seconds"] + allowance,
    }
    write(ROOT / "docs/lot_3a_mesures.json", measurement)
    write(WORK / "comparison.json", comparisons)
    print(
        json.dumps(
            {
                "comparisons": comparisons,
                "summary": {
                    key: value
                    for key, value in measurement.items()
                    if key
                    not in (
                        "paired_phases",
                        "conditional_full_scale",
                        "sample_scenarios",
                    )
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if any(
        value.get("secondary_differences")
        or value.get("business_profile_differences")
        or value.get("exact_differences")
        for value in comparisons.values()
    ):
        raise SystemExit(1)
    if measurement["measurement_business_parity_differences"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
