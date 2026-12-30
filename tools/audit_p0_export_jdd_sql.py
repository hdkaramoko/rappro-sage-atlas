"""Complément SQL en lecture seule : chronologie des liens et contrôles masqués.

À exécuter après audit_p0_export_jdd.py ; aucun accès aux paramètres du .env.
"""
import argparse
import csv
import json
import os
from pathlib import Path
from decimal import Decimal
from collections import Counter

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output/audit-p0-export-jdd"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=55458)
    parser.add_argument("--database", default="audit_export")
    parser.add_argument("--user", default="audit_export")
    parser.add_argument("--output", type=Path, default=OUT)
    parser.add_argument("--previous", type=Path, help="Répertoire de résultats du précédent audit à comparer.")
    args = parser.parse_args()
    output = args.output
    result = {}
    provenance = json.loads((output / "provenance.json").read_text(encoding="utf-8"))
    campaign_id = provenance["campaign_id"]
    with psycopg.connect(host="127.0.0.1", port=args.port, dbname=args.database, user=args.user,
                         password=os.getenv("AUDIT_EXPORT_PASSWORD", "audit_export_local"),
                         options="-c default_transaction_read_only=on -c application_name=audit_p0_export_jdd_sql",
                         row_factory=dict_row) as db:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        assert db.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] == "on"
        result["inventory_scope_counts"] = db.execute("""
            SELECT present,count(*) AS n,count(DISTINCT project_code) AS projects
            FROM reconciliation_campaigninventory WHERE campaign_id=%s GROUP BY present
        """, (campaign_id,)).fetchall()
        result["generated_scope_counts"] = db.execute("""
            SELECT c.state,c.included,l.active,count(*) AS n
            FROM reconciliation_salarycontribution c JOIN reconciliation_generatedsalaryline l ON l.id=c.line_id
            WHERE c.campaign_id=%s GROUP BY c.state,c.included,l.active
        """, (campaign_id,)).fetchall()
        result["generated_initial_count"] = db.execute("""
            SELECT count(*) AS n FROM reconciliation_salarycontribution c
            JOIN reconciliation_generatedsalaryline l ON l.id=c.line_id
            WHERE c.campaign_id=%s AND c.project_code=ANY(%s) AND c.included AND l.active
              AND c.state NOT IN ('DELETED','REPLACED','SUSPENDED')
        """, (campaign_id, provenance["initial_projects"])).fetchone()["n"]
        job = provenance.get("job")
        if job:
            since = job.get("started_at") or job["created_at"]
            result["generated_events_since_job_started"] = db.execute("""
                SELECT e.id,e.line_id,l.project_code,e.action,e.created_at,e.data
                FROM reconciliation_salaryevent e
                JOIN reconciliation_generatedsalaryline l ON l.id=e.line_id
                WHERE e.campaign_id=%s AND l.project_code=ANY(%s) AND e.created_at>=%s::timestamptz
                ORDER BY e.created_at,e.id
            """, (campaign_id, provenance["initial_projects"], since)).fetchall()
            atlas_count = sum(r["n"] for r in provenance["inventory_counts"] if r["project_code"] in provenance["initial_projects"])
            current_total = atlas_count + result["generated_initial_count"]
            result["job_scope_count_comparison"] = {"atlas_now": atlas_count,
                "generated_now": result["generated_initial_count"], "total_now": current_total,
                "job_total_rows": job["total_rows"], "delta": current_total - job["total_rows"]}
        result["all_campaign_links"] = db.execute("""
            SELECT i.campaign_id, i.project_code, i.source_id, i.id AS observation,
                   i.business_key, i.data->>'display_bap' AS bap, i.data->>'bap_status' AS status,
                   i.data->>'total_sage_charges' AS source_sage,
                   l.id AS link, l.active, l.amount, l.version, l.adjustment_version,
                   l.updated_at, l.comment,
                   count(a.id) FILTER (WHERE a.active) AS active_parts,
                   count(a.id) FILTER (WHERE NOT a.active) AS inactive_parts,
                   coalesce(sum(a.amount) FILTER (WHERE a.active),0) AS assigned,
                   coalesce(sum(a.amount) FILTER (WHERE a.active),0)-l.amount AS delta,
                   c.reason AS correction_reason, c.amount AS correction_amount,
                   c.active AS correction_active, c.version AS correction_version
            FROM reconciliation_manualreconciliation l
            JOIN reconciliation_campaigninventory i ON i.id=l.inventory_id
            LEFT JOIN reconciliation_manualallocation a ON a.link_id=l.id
            LEFT JOIN reconciliation_atlasadjustment c ON c.inventory_id=i.id
            GROUP BY i.id,l.id,c.id ORDER BY i.campaign_id,i.project_code,i.source_id
        """).fetchall()
        # Complète les identifiants descriptifs, indépendamment du contrôle moteur.
        baps = {r["observation"]: r["bap"] for r in result["all_campaign_links"]}
        anomalies = json.loads((output / "anomalies.json").read_text(encoding="utf-8"))
        for item in anomalies:
            item["bap"] = baps.get(item.get("observation"), item.get("bap"))
            if item.get("manual"):
                item["manual"]["bap"] = item["bap"]
        result["anomaly_sources"] = db.execute("""
            SELECT id, project_code, source_id, sage_missing_mask, data, jdd_source FROM reconciliation_campaigninventory
            WHERE id=ANY(%s) ORDER BY project_code,source_id
        """, (sorted({a["observation"] for a in anomalies if a.get("observation")}),)).fetchall()
        if args.previous:
            previous = json.loads((args.previous / "anomalies.json").read_text(encoding="utf-8"))
            previous_keys = sorted({a.get("business_key") or a["manual"]["business_key"] for a in previous if a.get("business_key") or a.get("manual")})
            result["previous_cases_current_sources"] = db.execute("""
                SELECT i.id,i.project_code,i.source_id,i.business_key,i.present,i.data,
                       c.reason,c.amount AS correction_amount,c.active AS correction_active,c.version AS correction_version
                FROM reconciliation_campaigninventory i
                LEFT JOIN reconciliation_atlasadjustment c ON c.inventory_id=i.id
                WHERE i.campaign_id=%s AND i.business_key=ANY(%s) ORDER BY i.project_code,i.source_id
            """, (campaign_id, previous_keys)).fetchall()
            result["previous_anomaly_identities"] = [{"project": a["project"], "source_id": a.get("source_id"), "code": a["code"]} for a in previous]
        result["collective_events"] = db.execute("""
            SELECT campaign_id, count(*) AS n,
                   count(*) FILTER (WHERE historical_context <> '{}'::jsonb) AS sealed
            FROM reconciliation_reviewevent
            WHERE snapshot ? 'collective_request' GROUP BY campaign_id ORDER BY campaign_id
        """).fetchall()
        result["migrations"] = db.execute("SELECT app,name FROM django_migrations ORDER BY app,name").fetchall()
        result["local_migrations_missing_in_dump"] = []
        applied = {(r["app"], r["name"]) for r in result["migrations"]}
        for folder in (ROOT / "app-suivi-reconciliation").glob("*/migrations"):
            for path in folder.glob("[0-9]*.py"):
                if (folder.parent.name, path.stem) not in applied:
                    result["local_migrations_missing_in_dump"].append(str(path.relative_to(ROOT)))
        # Contrôles indépendants : ne pas masquer entry_scope/inactive_assignment
        # derrière la première exception individual_distribution.
        findings = json.loads((output / "manual-links.json").read_text(encoding="utf-8"))
        for finding in findings:
            finding["bap"] = baps.get(finding["observation"])
        extra = []
        for finding in findings:
            if not finding["link_current"]:
                continue
            assigned = Decimal(finding["assigned"])
            confirmed = []
            scope = []
            for allocation in finding["active_allocations"]:
                if not allocation["eligible"] or allocation["campaign"] != campaign_id or allocation["project"] != finding["project"]:
                    scope.append(allocation["id"])
            for data in finding["controls"].values():
                if data:
                    confirmed.extend(a for a in data.get("confirmed_allocations", []) if str(a["line_key"]) == f'inventory:{finding["observation"]}')
            confirmed_total = sum((Decimal(str(a["amount"])) for a in confirmed), Decimal(0))
            extra.append({"observation": finding["observation"], "project": finding["project"], "link": finding["link"],
                          "retained": finding["retained"], "assigned": assigned,
                          "invalid_scope_allocations": scope, "confirmed_total": confirmed_total,
                          "inactive_assignment_would_block": finding["status"] == "Envoyé SAGE" and confirmed_total != Decimal(finding["retained"]),
                          "confirmed_matches_assigned": confirmed_total == assigned,
                          "confirmed": confirmed})
        result["independent_manual_checks"] = extra
        # Historiques de toutes les campagnes pour les mêmes clés métier.
        keys = sorted({a.get("business_key") or a["manual"]["business_key"] for a in anomalies if a.get("business_key") or a.get("manual")} | (set(previous_keys) if args.previous else set()))
        result["origin_actions"] = db.execute("""
            SELECT i.campaign_id, i.project_code, i.source_id, a.id, a.inventory_id,
                   a.kind, a.created_at, a.actor_id, a.before, a.after, a.historical_context
            FROM reconciliation_campaignaction a
            JOIN reconciliation_campaigninventory i ON i.id=a.inventory_id
            WHERE i.business_key=ANY(%s) ORDER BY a.created_at,a.id
        """, (keys,)).fetchall()
        result["accounting_affected_projects"] = db.execute("""
            SELECT campaign_id,project_code,atlas,sage,gap,state,data
            FROM reconciliation_accountingproject WHERE campaign_id=%s AND project_code=ANY(%s)
        """, (campaign_id, sorted({a["project"] for a in anomalies}))).fetchall()
        targeted_path = output / "affected-projects/project-comparisons.json"
        if not targeted_path.exists():
            targeted_path = output / "project-comparisons.json"
        if targeted_path.exists():
            targeted = json.loads(targeted_path.read_text(encoding="utf-8"))
            accounting = {r["project_code"]: r for r in result["accounting_affected_projects"]}
            analytical = []
            for code, values in targeted.items():
                rows = [a for a in anomalies if a["project"] == code]
                if not rows or any(not a.get("manual") for a in rows):
                    continue
                # Analyse arithmétique séparée, sans modifier ni appeler effects()
                # sur des données altérées et sans produire de lignes exportables.
                contribution = sum((Decimal(a["manual"]["atlas_retained"] if a["manual"]["status"] == "Comptabilisé" else a["manual"]["assigned"]) for a in rows), Decimal(0))
                totals = accounting[code]["data"].get("totals", {})
                expected, outside = totals.get("atlas"), totals.get("outside_atlas")
                arithmetic = Decimal(values["successful_row_subtotal"]) + contribution - Decimal(outside or 0)
                available = not values["indeterminate"] and expected is not None and outside is not None
                analytical.append({"project": code, "analytical_amount": arithmetic,
                                   "accounting_amount": expected, "comparable": available,
                                   "delta": arithmetic - Decimal(expected) if available else None,
                                   "note": "Diagnostic arithmétique, pas une reconstruction réussie."})
            result["blocked_project_arithmetic"] = analytical
        sources = {r["id"]: r for r in result["anomaly_sources"]}
        checks = {r["observation"]: r for r in extra}
        for item in anomalies:
            finding = item.get("manual") or item
            if not item.get("observation"):
                continue
            source = sources[item["observation"]]
            data, exact = source["data"], source["jdd_source"].get("values", {})
            finding["sage_missing_mask"] = source["sage_missing_mask"]
            finding["sage_documents"] = ", ".join(sorted({a["document"] for a in finding.get("active_allocations", []) if a.get("document")})) or item.get("atlas_document") or ""
            finding["validation_state"] = (item.get("review_details") or finding.get("review") or {}).get("state", "MANUAL_LINK_CURRENT" if item.get("manual") else "UNAVAILABLE")
            for name, column, canonical in (("atlas_project_exact", "Total charges projet (€)", "total_project_charges"), ("atlas_sage_exact", "Total charges SAGE (€)", "total_sage_charges")):
                finding[name] = exact[column]["value"] if exact.get(column) else data.get(canonical)
            finding["atlas_reference_original"] = data.get("total_sage_charges") if data.get("total_sage_charges") is not None else data.get("total_project_charges")
            origin = [r for r in result["origin_actions"] if r["source_id"] == item["source_id"] and r["project_code"] == item["project"] and r["kind"] == "LINK"]
            finding["origin_campaign"] = origin[0]["campaign_id"] if origin else None
            carries = [r for r in item.get("history", []) if r["kind"] == "CARRY"]
            finding["carry_from_campaign"] = carries[-1]["after"].get("origin_campaign") if carries else None
            item["additional_controls"] = {"manual": checks.get(item["observation"]), "project_arithmetic": next((r for r in result.get("blocked_project_arithmetic", []) if r["project"] == item["project"]), None)}
    (output / "sql-details.json").write_text(json.dumps(result, ensure_ascii=False, default=str), encoding="utf-8")
    (output / "anomalies.json").write_text(json.dumps(anomalies, ensure_ascii=False, default=str), encoding="utf-8")
    (output / "manual-links.json").write_text(json.dumps(findings, ensure_ascii=False, default=str), encoding="utf-8")
    from audit_p0_export_jdd import write_anomaly_csv
    write_anomaly_csv(anomalies, output / "anomalies-export-jdd.csv")
    if args.previous:
        before = {(a["project"], a["source_id"]): a for a in previous if a.get("source_id")}
        after = {(a["project"], a["source_id"]): a for a in anomalies if a.get("source_id")}
        current_links = {(a["project"], a["source_id"]): a for a in findings}
        current_sources = {(a["project_code"], a["source_id"]): a for a in result["previous_cases_current_sources"]}
        evolution = []
        for identity in sorted(before.keys() | after.keys()):
            old, new = before.get(identity), after.get(identity)
            link = current_links.get(identity) or (new or {}).get("manual") or {}
            source = current_sources.get(identity)
            status = "persistant" if old and new else "nouveau" if new else "non_bloquant" if source and source["present"] else "absent_du_flux"
            evolution.append({"project": identity[0], "source_id": identity[1], "evolution": status,
                              "old_code": old["code"] if old else None, "new_code": new["code"] if new else None,
                              "old_retained": (old.get("manual") or old.get("context") or {}).get("retained") if old else None,
                              "old_assigned": (old.get("manual") or old.get("context") or {}).get("assigned") if old else None,
                              "current_retained": link.get("retained"), "current_assigned": link.get("assigned"),
                              "current_link": link.get("link"), "current_link_is_effective": link.get("link_current"),
                              "correction": source.get("correction_amount") if source else None,
                              "correction_active": source.get("correction_active") if source else None})
        result["evolution"] = evolution
        with (output / "evolution-blocages.csv").open("w", encoding="utf-8-sig", newline="") as out:
            if evolution:
                writer = csv.DictWriter(out, list(evolution[0]), delimiter=";")
                writer.writeheader()
                writer.writerows(evolution)
        (output / "sql-details.json").write_text(json.dumps(result, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps({"links_by_campaign": dict(Counter(r["campaign_id"] for r in result["all_campaign_links"])),
                      "collective_events": result["collective_events"],
                      "missing_local_migrations": result["local_migrations_missing_in_dump"],
                      "extra_manual_checks": len(extra),
                      "entry_scope_blockers": sum(bool(r["invalid_scope_allocations"]) for r in extra),
                      "inactive_assignment_blockers": sum(r["inactive_assignment_would_block"] for r in extra),
                      "origin_actions": len(result["origin_actions"])}, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
