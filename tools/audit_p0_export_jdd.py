"""Audit autonome du dump restauré : connexion locale imposée, transaction READ ONLY.

Usage : app-suivi-reconciliation/.venv/Scripts/python.exe tools/audit_p0_export_jdd.py
Le PostgreSQL isolé doit être restauré avant exécution. Aucun worker d'export,
recalcul de cadrage, migration ou méthode save() n'est appelé.
"""
import argparse
import csv
import json
import os
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import islice
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "app-suivi-reconciliation"))


def encoded(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def write_anomaly_csv(anomalies, path):
    fields = ["project", "source_id", "bap", "atlas_document", "sage_documents", "observation", "code", "message", "initial_scope", "family", "link", "link_current", "validation_state", "link_actor_id", "link_updated", "origin_campaign", "carry_from_campaign", "sage_missing_mask", "atlas_original", "atlas_project_exact", "atlas_sage_exact", "atlas_project_original", "atlas_sage_original", "atlas_reference_original", "atlas_retained", "retained", "assigned", "delta", "sage_selected_total", "active_allocations", "inactive_allocations", "adjustment", "review", "review_details", "contributions", "control_details", "additional_controls", "history", "review_history"]
    with path.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fields, delimiter=";")
        writer.writeheader()
        for item in anomalies:
            merged = {**(item.get("manual") or {}), **item}
            writer.writerow({k: encoded(merged[k]) if isinstance(merged.get(k), (dict, list)) else merged.get(k) for k in fields})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=55458)
    parser.add_argument("--database", default="audit_export")
    parser.add_argument("--user", default="audit_export")
    parser.add_argument("--job", default="5f993868-4636-458f-851d-1f627aa4178a")
    parser.add_argument("--output", type=Path, default=ROOT / "output/audit-p0-export-jdd")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--projects", nargs="+", help="Diagnostic ciblé ; utiliser un répertoire de sortie distinct.")
    parser.add_argument("--skip-strict", action="store_true", help="Ne pas répéter la reproduction initiale pour un diagnostic ciblé.")
    args = parser.parse_args()
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.import_test_settings"
    from django.conf import settings
    # Remplacement avant django.setup(), y compris si un .env contient une cible distante.
    settings.DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql", "HOST": "127.0.0.1",
        "PORT": str(args.port), "NAME": args.database, "USER": args.user,
        "PASSWORD": os.environ.get("AUDIT_EXPORT_PASSWORD", "audit_export_local"),
        "OPTIONS": {"options": "-c default_transaction_read_only=on -c application_name=audit_p0_export_jdd"},
        "CONN_MAX_AGE": 0,
    }}
    settings.DEBUG = False
    import django
    django.setup()
    from django.db import connection, transaction
    from django.db.models import Count
    from reconciliation.models import (
        Campaign, CampaignInventory, CampaignAction, ManualAllocation,
        ManualReconciliation, ReviewEvent, SalaryContribution,
    )
    from reconciliation.export_models import ExportRequest
    from reconciliation.corrected_jdd import Reconstruction, ReconstructionBlocked, DecisionBatch
    from reconciliation.business import retained_amount
    from reconciliation.incomplete_accounting import current_manual_link
    from reconciliation.reexamination import with_pending_flag
    from reconciliation.review import is_current, effective

    args.output.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor.execute("SELECT current_database(), inet_server_addr()::text, inet_server_port(), current_setting('transaction_read_only'), version()")
            server = cursor.fetchone()
            assert server[3] == "on" and settings.DATABASES["default"]["HOST"] == "127.0.0.1"
            cursor.execute("SELECT app, name FROM django_migrations ORDER BY app, name")
            migrations = cursor.fetchall()
        campaigns = list(Campaign.all_objects.values("id", "name", "created_at", "is_current", "published", "inventory_complete", "inventory_state", "previous_id", "file_hash"))
        job = ExportRequest.objects.filter(pk=args.job).first()
        campaign = Campaign.all_objects.get(pk=job.campaign_id) if job else Campaign.all_objects.get(is_current=True)
        initial = set(job.projects) if job else set(campaign.matrix_projects.values_list("project_code", flat=True))
        info = {
            "server": server, "campaigns": campaigns, "campaign_id": campaign.pk,
            "metadata": campaign.metadata, "migrations": migrations,
            "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
            "job": ({f.name: getattr(job, f.attname) for f in job._meta.fields if f.name not in ("location",)} if job else None),
            "initial_projects": sorted(initial), "completed": False,
        }
        (args.output / "provenance.json").write_text(encoded(info), encoding="utf-8")
        print(encoded({"campaign": campaign.pk, "job_found": bool(job), "initial_projects": len(initial), "server": server}), flush=True)
        if args.probe:
            return

        # Reproduction stricte : le vrai générateur, sans écrire de fichier Excel ou de job.
        strict = Reconstruction(campaign, sorted(initial))
        strict_rows = 0
        try:
            for _ in (() if args.skip_strict else strict):
                strict_rows += 1
            info["strict_reproduction"] = {"skipped": True} if args.skip_strict else {"rows": strict_rows, "blocked": False}
        except ReconstructionBlocked as exc:
            info["strict_reproduction"] = {"rows_before_failure": strict_rows, "message": str(exc), **vars(exc)}
        print(encoded({"strict_reproduction": info["strict_reproduction"]}), flush=True)

        counts = list(CampaignInventory.objects.filter(campaign=campaign, present=True).values("project_code").annotate(n=Count("pk")).order_by("project_code"))
        generated_projects = set(SalaryContribution.objects.filter(
            campaign=campaign, included=True, line__active=True
        ).exclude(state__in=("DELETED", "REPLACED", "SUSPENDED")).values_list("project_code", flat=True))
        all_projects = {r["project_code"] for r in counts} | generated_projects
        projects = sorted(code for code in all_projects if not args.projects or code in args.projects)
        info["requested_projects"] = args.projects
        info["inventory_counts"] = counts
        info["manual_links"] = list(ManualReconciliation.objects.filter(inventory__campaign=campaign).values("active").annotate(n=Count("pk")))
        engine = Reconstruction(campaign, projects)
        anomalies = []
        manual_findings = []
        project_totals = {}
        families = Counter()
        scanned = 0
        # Diagnostic seulement : chaque ligne est évaluée indépendamment ; toute erreur
        # est enregistrée, et aucun résultat de cette boucle ne constitue un export.
        for code in projects:
            total, precision, indeterminate, failed = Decimal(0), defaultdict(Decimal), False, 0
            query = with_pending_flag(CampaignInventory.objects.filter(
                campaign=campaign, project_code=code, present=True
            )).select_related("adjustment", "inventory_match").order_by("fiscal_year", "source_id", "pk")
            stream = query.iterator(chunk_size=500)
            while batch := list(islice(stream, 500)):
                context = DecisionBatch(campaign, batch)
                for obs in batch:
                    obs.campaign = campaign
                    scanned += 1
                    link = getattr(obs, "inventory_match", None)
                    current = current_manual_link(obs)
                    review = context.reviews.get(obs.business_key)
                    finding = None
                    if link:
                        active = context.manual[link.pk]
                        assigned = sum((a.amount for a in active), Decimal(0))
                        delta = assigned - link.amount
                        sign = any(a.amount * link.amount < 0 or a.entry.amount is not None and a.amount * a.entry.amount < 0 for a in active)
                        family = "exact"
                        if not active:
                            family = "no_active_allocation"
                        elif sign:
                            family = "sign_inconsistency"
                        elif delta:
                            family = "precision_within_campaign_tolerance" if abs(delta) <= Decimal(str(campaign.metadata.get("tolerance", "0.01"))) else "partial" if abs(assigned) < abs(link.amount) else "excess"
                        finding = {
                            "project": code, "observation": obs.pk, "source_id": obs.source_id,
                            "business_key": obs.business_key, "bap": obs.data.get("display_bap"),
                            "atlas_document": obs.data.get("sage_document_number"),
                            "status": obs.data.get("bap_status"), "link": link.pk,
                            "link_active": link.active, "link_current": bool(current),
                            "family": family, "initial_scope": code in initial,
                            "atlas_original": obs.data.get(campaign.metadata.get("amount_field")),
                            "atlas_project_original": obs.data.get("total_project_charges"),
                            "atlas_sage_original": obs.data.get("total_sage_charges"),
                            "atlas_retained": retained_amount(obs), "retained": link.amount,
                            "assigned": assigned, "delta": delta,
                            "sage_selected_total": sum((a.entry.amount or Decimal(0) for a in active), Decimal(0)),
                            "active_allocations": [{"id": a.pk, "entry": a.entry_id, "ref": a.entry.entry_ref, "document": a.entry.data.get("entry", {}).get("document"), "amount": a.amount, "sage_amount": a.entry.amount, "eligible": a.entry.eligible, "campaign": a.entry.campaign_id, "project": a.entry.project_code, "control_key": a.entry.control_key} for a in active],
                            "link_version": link.version, "link_adjustment_version": link.adjustment_version,
                            "link_updated": link.updated_at, "link_actor_id": link.actor_id,
                            "link_comment": link.comment,
                            "adjustment": ({"reason": obs.adjustment.reason, "amount": obs.adjustment.amount, "active": obs.adjustment.active, "version": obs.adjustment.version} if getattr(obs, "adjustment", None) else None),
                            "review": ({"line": review.line_id, "state": review.line.state, "current": is_current(review.line), "decision": review.decision, "effective": effective(review.line), "validation_origin_id": review.line.validation_origin_id} if review else None),
                            "controls": {k: context.controls.get(k) for k in {obs.control_key, *(a.entry.control_key for a in active)}},
                        }
                        manual_findings.append(finding)
                    try:
                        row, amount, differences = engine._atlas_row(obs, context)
                        total += amount if amount is not None else Decimal(0)
                        indeterminate |= amount is None
                        for column, difference in differences.items():
                            precision[column] += difference
                    except (ReconstructionBlocked, ValueError, TypeError, ArithmeticError, KeyError) as exc:
                        failed += 1
                        item = {"project": code, "observation": obs.pk, "source_id": obs.source_id,
                                "business_key": obs.business_key, "status": obs.data.get("bap_status"),
                                "initial_scope": code in initial, "code": getattr(exc, "code", "invalid_effective_data"), "message": str(exc),
                                "context": vars(exc), "manual": finding,
                                "retained": getattr(exc, "retained", None), "assigned": getattr(exc, "assigned", None),
                                "atlas_project_original": obs.data.get("total_project_charges"),
                                "atlas_sage_original": obs.data.get("total_sage_charges"),
                                "review_details": ({"line": review.line_id, "state": review.line.state, "current": is_current(review.line), "decision": review.decision, "effective": effective(review.line), "validation_origin_id": review.line.validation_origin_id} if review else None),
                                "contributions": [{"id": c.pk, "control_id": c.control_id, "control_key": c.control.key, "amount": c.amount, "entries": c.entries} for c in context.contributions.get(review.line_id if review else None, [])],
                                "control_details": {key: context.controls.get(key) for key in {obs.control_key, *(c.control.key for c in context.contributions.get(review.line_id if review else None, []))}},
                                "review": review.decision if review else None,
                                "bap": obs.data.get("display_bap"), "atlas_document": obs.data.get("sage_document_number")}
                        if finding:
                            for name in ("retained", "assigned"):
                                if item[name] is None:
                                    item[name] = finding[name]
                        if item["retained"] is not None and item["assigned"] is not None:
                            item["delta"] = item["assigned"] - item["retained"]
                        anomalies.append(item)
                        families[item["code"]] += 1
                if scanned >= 10000 and scanned % 10000 < 500:
                    print(encoded({"scanned": scanned, "blockers": len(anomalies), "seconds": round(time.monotonic() - started)}), flush=True)
            for contribution in SalaryContribution.objects.filter(campaign=campaign, project_code=code, included=True, line__active=True).exclude(state__in=("DELETED", "REPLACED", "SUSPENDED")).select_related("line", "entry").order_by("line__fiscal_year", "line_id").iterator(chunk_size=500):
                try:
                    engine._generated_row(contribution)
                    total += contribution.amount
                except (ReconstructionBlocked, ValueError, TypeError, ArithmeticError, KeyError) as exc:
                    failed += 1
                    anomalies.append({"project": code, "generated_line": contribution.line_id, "code": getattr(exc, "code", "invalid_effective_data"), "message": str(exc), "initial_scope": code in initial, "context": vars(exc)})
                    families[getattr(exc, "code", "invalid_effective_data")] += 1
            if not failed:
                try:
                    engine._compare(code, total, precision, indeterminate)
                except ReconstructionBlocked as exc:
                    anomalies.append({"project": code, "code": exc.code, "message": str(exc), "initial_scope": code in initial, "context": vars(exc)})
                    families[exc.code] += 1
            project_totals[code] = {"successful_row_subtotal": total, "blocked_rows": failed, "indeterminate": indeterminate, "comparison": engine.summary.comparisons.get(code), "precision": dict(precision)}

        # Enrichissement en ensembles, après détection ; pas de N+1 sur l'historique.
        bad_ids = {a["observation"] for a in anomalies if a.get("observation")}
        evidence = defaultdict(list)
        inactive = defaultdict(list)
        for offset in range(0, len(bad_ids), 500):
            ids = sorted(bad_ids)[offset:offset + 500]
            for event in CampaignAction.objects.filter(inventory_id__in=ids).order_by("pk").values("id", "inventory_id", "kind", "before", "after", "actor_id", "created_at", "historical_context"):
                evidence[event["inventory_id"]].append(event)
            for allocation in ManualAllocation.objects.filter(link__inventory_id__in=ids, active=False).values("id", "link_id", "link__inventory_id", "entry_id", "amount", "entry__entry_ref", "entry__data"):
                inactive[allocation["link__inventory_id"]].append(allocation)
        line_ids = {a["review_details"]["line"] for a in anomalies if a.get("review_details")}
        review_events = defaultdict(list)
        for event in ReviewEvent.objects.filter(line_id__in=line_ids).order_by("pk").values("id", "line_id", "campaign_id", "snapshot", "actor_id", "created_at", "historical_context"):
            review_events[event["line_id"]].append(event)
        for item in anomalies:
            obs_id = item.get("observation")
            item["history"] = evidence.get(obs_id, [])
            item["inactive_allocations"] = inactive.get(obs_id, [])
            finding = item.get("manual")
            if finding and finding.get("review"):
                item["review_history"] = review_events.get(finding["review"]["line"], [])
            elif item.get("review_details"):
                item["review_history"] = review_events.get(item["review_details"]["line"], [])
        info.update(completed=True, scanned=scanned, projects=len(projects),
                    blocking_counts=dict(families), blocking_rows=len(anomalies),
                    initial_blocking_rows=sum(a["initial_scope"] for a in anomalies),
                    manual_families=dict(Counter(("current:" if f["link_current"] else "noncurrent:") + f["family"] for f in manual_findings)),
                    elapsed_seconds=round(time.monotonic() - started, 2))
        for filename, value in (("provenance.json", info), ("anomalies.json", anomalies), ("manual-links.json", manual_findings), ("project-comparisons.json", project_totals)):
            (args.output / filename).write_text(encoded(value), encoding="utf-8")
        write_anomaly_csv(anomalies, args.output / "anomalies-export-jdd.csv")
        print(encoded({k: info[k] for k in ("completed", "scanned", "projects", "blocking_counts", "blocking_rows", "initial_blocking_rows", "manual_families", "elapsed_seconds")}), flush=True)


if __name__ == "__main__":
    main()
