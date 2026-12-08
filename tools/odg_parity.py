"""Recette A/B sur SQLite isolé. Ne lit ni n'écrit la base applicative.

Exemple : python tools/odg_parity.py import --checkout . --database .work_odg/B.sqlite3
          --bundle .work_odg/B_04122026.jsonl --snapshot .work_odg/B.jsonl
Le même outil accepte le checkout du commit de référence pour A.
"""

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import sys


def configure(checkout, database):
    checkout, database = checkout.resolve(), database.resolve()
    # La recette reste dans le répertoire explicitement réservé à ses artefacts.
    workspace = Path(__file__).resolve().parents[1]
    if not database.is_relative_to(workspace / ".work_odg") or database.name == "db.sqlite3":
        raise ValueError("La base de recette doit être située dans .work_odg et nommée explicitement")
    database.parent.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(checkout / "app-suivi-reconciliation"))
    sys.path.insert(1, str(checkout))
    import os
    os.environ["DJANGO_SETTINGS_MODULE"] = "config.settings"
    from django.conf import settings
    settings.DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(database),
                                      "OPTIONS": {"timeout": 60}}}
    settings.DEBUG = False
    settings.MATCHING_JOB_ROOT = database.parent / (database.stem + "-jobs")
    settings.MATCHING_JOB_ROOT.mkdir(exist_ok=True)
    import django
    django.setup()


def snapshot(path):
    from reconciliation.models import Campaign, ControlContribution, ManualAllocation
    from reconciliation_contract.odg import atlas_id
    from reconciliation.accounting_models import AccountingProject
    c = Campaign.objects.get(is_current=True)
    with path.open("w", encoding="utf-8") as out:
        def emit(data):
            out.write(json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n")
        projects = c.inventory.values_list("project_code", flat=True).union(
            c.sage_inventory.values_list("project_code", flat=True)).order_by("project_code")
        total_groups, total_atlas, total_sage, total_documents, rules = 0, 0, 0, 0, defaultdict(int)
        for project in projects.iterator(chunk_size=100):
            atlas, sage = defaultdict(list), defaultdict(list)
            inventory, documents = [], set()
            for key, data in c.inventory.filter(project_code=project, present=True).values_list("control_key", "data"):
                atlas[key].append(list(atlas_id(data)))
                inventory.append({"id": list(atlas_id(data)), "key": key, "status": data["bap_status"],
                                  "amount": data.get("total_sage_charges")})
                total_atlas += 1
            for key, ref, eligible, data in c.sage_inventory.filter(project_code=project).values_list("control_key", "entry_ref", "eligible", "data"):
                sage[key].append({"ref": ref, "eligible": eligible, "exclusion_reason": data.get("exclusion_reason", "")})
                entry = data["entry"]
                documents.add((entry["fiscal_year"], entry["journal"], entry["document"]))
                total_sage += 1
            total_documents += len(documents)
            emit({"type": "inventory", "project": project, "rows": sorted(inventory, key=lambda v: v["id"])})
            allocations = defaultdict(list)
            for key, source, amount, refs in ControlContribution.objects.filter(control__campaign=c,
                    line__transaction__project__code=project).values_list("control__key", "line__transaction__business_key", "amount", "entries"):
                allocations[key].append({"source": source, "amount": str(amount), "refs": sorted(refs), "kind": "VALIDATION"})
            for key, source, amount, ref in ManualAllocation.objects.filter(link__inventory__campaign=c,
                    entry__project_code=project, active=True).values_list("entry__control_key", "link__inventory__business_key", "amount", "entry__entry_ref"):
                allocations[key].append({"source": source, "amount": str(amount), "refs": [ref], "kind": "MANUAL"})
            decisions = []
            for source, decision in c.reviews.filter(project__code=project).values_list("source", "decision"):
                decisions.append({"source_id": source.get("source_id"), "decision": {k: decision.get(k) for k in
                    ("validation_source", "auto_validation_rule", "state", "current", "effective", "comment")}})
            emit({"type": "decisions", "project": project, "rows": sorted(decisions, key=lambda v: str(v["source_id"]))})
            from django.db.models import Q
            business = []
            for source in c.inventory.filter(project_code=project, present=True).filter(
                    Q(adjustment__isnull=False) | Q(inventory_match__isnull=False) | Q(business_events__isnull=False)
                    ).distinct().select_related("adjustment__actor", "inventory_match__actor"):
                correction, link = getattr(source, "adjustment", None), getattr(source, "inventory_match", None)
                business.append({"source": list(atlas_id(source.data)), "version": source.business_version,
                    "correction": {"active": correction.active, "reason": correction.reason, "amount": str(correction.amount),
                        "comment": correction.comment, "version": correction.version,
                        "actor": correction.actor.username if correction.actor else None} if correction else None,
                    "link": {"active": link.active, "amount": str(link.amount), "comment": link.comment, "version": link.version,
                        "actor": link.actor.username if link.actor else None} if link else None,
                    "events": list(source.business_events.order_by("pk").values_list("kind", "actor__username"))})
            emit({"type": "business_decisions", "project": project, "rows": sorted(business, key=lambda v: v["source"])})
            accounting = {row["control__key"]: {k: str(v) if k in ("atlas", "sage", "gap") else v
                for k, v in row.items() if k != "control__key"} for row in c.accounting_groups.filter(project_code=project).values(
                    "control__key", "piece_type", "atlas", "sage", "gap", "state")}
            for control in c.global_controls.filter(project_code=project).order_by("key").iterator(chunk_size=100):
                d = control.current_data or control.data
                if d.get("odg_retired"):
                    continue
                total_groups += 1
                rule = d.get("odg", {}).get("rule", "SOURCE")
                rules[rule] += 1
                emit({"type": "control", "project": project, "key": control.key, "rule": rule,
                      "kind": d.get("odg", {}).get("kind"), "accounting": accounting.get(control.key),
                      "atlas": sorted(d.get("atlas_ids", atlas[control.key])),
                      "allocations": sorted(allocations[control.key], key=lambda v: (v["kind"], v["source"], v["refs"])),
                      "sage": sorted(sage[control.key], key=lambda v: v["ref"]),
                      "state": d["state"], "current_state": control.current_state,
                      "has_pending": control.has_pending, "odg_rule": control.odg_rule,
                      "sage_incomplete_count": control.sage_incomplete_count,
                      "amounts": {k: d.get(k) for k in
                          ("accounted_total", "sage_total", "confirmed_sent_total", "gap")},
                      "reasons": d.get("reasons", []), "trace": sorted(d.get("odg_trace", []),
                          key=lambda v: (v["atlas_id"], v["rule"]))})
        for a in AccountingProject.objects.filter(campaign=c).order_by("project_code").iterator(chunk_size=100):
            emit({"type": "accounting", "project": a.project_code, "state": a.state,
                  "atlas": str(a.atlas), "sage": str(a.sage), "gap": str(a.gap)})
        summary = {"atlas_lines": total_atlas, "sage_entries": total_sage, "sage_documents": total_documents,
                   "control_groups": total_groups,
                   "rules": dict(rules), "odg_summary": c.metadata.get("odg_summary", {})}
        emit({"type": "summary", **summary})
        print(json.dumps(summary, ensure_ascii=False), flush=True)


def compare(a, b, output):
    def read(path):
        result = {}
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                if row["type"] != "summary":
                    result[(row["type"], row["project"], row.get("key", ""))] = row
        return result
    left, right = read(a), read(b)
    differences = []
    projects = defaultdict(Counter)
    for key in sorted(left.keys() | right.keys()):
        if left.get(key) != right.get(key):
            category = "APPEARED" if key not in left else "DISAPPEARED" if key not in right else "MODIFIED"
            projects[key[1]][key[0] + ":" + category] += 1
            differences.append({"identity": key, "change": category, "before": left.get(key), "after": right.get(key)})
    counts = []
    for rows in (left, right):
        summary = defaultdict(Counter)
        for row in rows.values():
            if row["type"] == "control":
                summary[row["project"], row["rule"]].update(groups=1, atlas_members=len(row["atlas"]), sage_members=len(row["sage"]))
        counts.append(summary)
    csv_path = output.with_suffix(".csv")
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(["project", "rule", "groups_before", "groups_after", "atlas_members_before", "atlas_members_after", "sage_members_before", "sage_members_after"])
        for project, rule in sorted(counts[0].keys() | counts[1].keys()):
            before, after = counts[0][project, rule], counts[1][project, rule]
            writer.writerow([project, rule, before["groups"], after["groups"], before["atlas_members"], after["atlas_members"], before["sage_members"], after["sage_members"]])
    accounting_path = output.with_name(output.stem + "_cadrage.csv")
    with accounting_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        fields = ("atlas", "sage", "gap", "state")
        writer.writerow(["project", *(field + suffix for field in fields for suffix in ("_before", "_after"))])
        for key in sorted(k for k in left.keys() | right.keys() if k[0] == "accounting"):
            writer.writerow([key[1], *(rows.get(key, {}).get(field, "") for field in fields for rows in (left, right))])
    output.write_text(json.dumps({"differences": len(differences), "compared_projects": len({key[1] for key in left.keys() | right.keys()}),
                                 "project_rule_table": str(csv_path), "project_accounting_table": str(accounting_path),
                                 "projects": dict(projects), "details": differences}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"{len(differences)} différences ; {output}")
    return bool(differences)


def audit(bundles, output):
    report = {}
    for path in bundles:
        raw_hash, stream_hash, sections = hashlib.sha256(), hashlib.sha256(), {}
        counts, groups, lines = Counter(), Counter(), Counter()
        eligibility, excluded_prefixes = Counter(), Counter()
        odg_population, odg_unmatched, odg_protected, sage_residuals = 0, 0, 0, 0
        footer = None
        with path.open("rb") as source:
            for raw in source:
                raw_hash.update(raw)
                row = json.loads(raw)
                kind = row.get("type", "footer")
                counts[kind] += 1
                if "complete" in row:
                    footer = row
                else:
                    stream_hash.update((json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n").encode())
                if kind in ("inventory", "bap_history", "proposal"):
                    data = row
                elif kind == "sage_inventory":
                    data = {k: v for k, v in row["data"].items() if k not in ("signature", "eligible", "exclusion_reason")}
                    eligible = row["data"]["eligible"]
                    eligibility["eligible" if eligible else "excluded"] += 1
                    if not eligible:
                        excluded_prefixes[row["data"]["entry"]["document"][:3]] += 1
                else:
                    data = None
                if data is not None:
                    sections.setdefault(kind, hashlib.sha256()).update(json.dumps(data, sort_keys=True, ensure_ascii=False).encode())
                if kind == "odg_plan":
                    result = row["data"].get("result") or {}
                    odg_population += result.get("atlas_count", 0)
                    odg_unmatched += len(result.get("unmatched", []))
                    odg_protected += len(result.get("protected", []))
                    sage_residuals += len(row["data"].get("sage_residuals", []))
                    for group in result.get("matches", []):
                        groups[group["rule"]] += 1
                        lines[group["rule"]] += len(group["atlas_ids"])
        report[str(path)] = {"sha256": raw_hash.hexdigest(), "counts": dict(counts), "footer": footer,
                            "integrity_ok": bool(footer and footer.get("stream_sha256") == stream_hash.hexdigest()),
                            "sections": {k: v.hexdigest() for k, v in sections.items()},
                            "sage_eligibility": dict(eligibility), "excluded_document_prefixes": dict(excluded_prefixes),
                            "odg_groups": dict(groups), "odg_lines": dict(lines),
                            "odg_population": odg_population, "odg_unmatched": odg_unmatched,
                            "odg_protected": odg_protected, "sage_residuals": sage_residuals}
        print(f"Audit terminé : {path}", flush=True)
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    imp = sub.add_parser("import")
    for name in ("checkout", "database", "bundle", "snapshot"):
        imp.add_argument("--" + name, type=Path, required=True)
    imp.add_argument("--next-bundle", type=Path, help="Teste le report du même lien H→S1 sur une deuxième campagne synthétique")
    imp.add_argument("--project-index", action="store_true", help="Même index physique Atlas dans les deux bases A/B, avant import")
    exp = sub.add_parser("export")
    exp.add_argument("--checkout", type=Path, required=True)
    exp.add_argument("--inputs", type=Path, default=Path("data/inputs"))
    exp.add_argument("--bundle", type=Path, required=True)
    exp.add_argument("--excluded-prefixes", nargs="*", default=["CLO"])
    exp.add_argument("--synthetic", choices=("manual", "automatic"))
    diff = sub.add_parser("compare")
    for name in ("a", "b", "output"):
        diff.add_argument("--" + name, type=Path, required=True)
    aud = sub.add_parser("audit")
    aud.add_argument("--bundles", type=Path, nargs="+", required=True)
    aud.add_argument("--output", type=Path, required=True)
    snap = sub.add_parser("snapshot")
    for name in ("checkout", "database", "snapshot"):
        snap.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    if args.command == "compare":
        return compare(args.a, args.b, args.output)
    if args.command == "audit":
        audit(args.bundles, args.output)
        return 0
    if args.command == "export":
        sys.path.insert(0, str(args.checkout.resolve()))
        if args.synthetic:
            import importlib.util
            fixture = Path(__file__).resolve().parents[1] / "examples/odg_plan_fixture.py"
            spec = importlib.util.spec_from_file_location("parity_fixture", fixture)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            args.bundle.parent.mkdir(parents=True, exist_ok=True)
            generated = module.generate(args.bundle.parent, automatic=args.synthetic == "automatic")
            if generated.resolve() != args.bundle.resolve():
                import shutil
                shutil.copyfile(generated, args.bundle)
            return 0
        from reconciliation import config
        config.SAGE_EXCLUDED_PREFIXES = args.excluded_prefixes
        from reconciliation.main import main as export_main
        inputs = args.inputs.resolve()
        return export_main(["--atlas", str(inputs / "JDD.xlsx"), "--sage", str(inputs / "ZLISTPJT.csv"),
            "--year", "2026", "--review-output", str(args.bundle.resolve()),
            "--atlas-projects", str(inputs / "ProjetAtlas.xlsx"), "--department-mapping", str(inputs / "transcodification.xlsx"),
            "--bap-extract", str(inputs / "ExtractionBap.xlsx")])
    configure(args.checkout, args.database)
    if args.command == "snapshot":
        snapshot(args.snapshot)
        return 0
    from django.core.management import call_command
    from django.db import connection
    print(f"Base isolée : {connection.settings_dict['NAME']}", flush=True)
    call_command("migrate", interactive=False, verbosity=0)
    if args.project_index:
        with connection.cursor() as cursor:
            cursor.execute("CREATE INDEX IF NOT EXISTS atlas_campaign_project_idx "
                           "ON reconciliation_campaigninventory (campaign_id, project_code, present)")
        print("Index physique campagne/projet/présence activé avant import", flush=True)
    call_command("import_review_bundle", str(args.bundle.resolve()))
    if args.next_bundle:
        from accounts.models import User
        from reconciliation.models import Campaign
        from reconciliation.business import confirm_inventory_link
        c = Campaign.objects.get(is_current=True)
        user, _ = User.objects.get_or_create(username="parity-reviewer", defaults={"is_staff": True})
        h = c.inventory.get(source_id="H")
        s1 = c.sage_inventory.get(document="ODG009")
        confirm_inventory_link(h.pk, user, entry_ids=[s1.pk], comment="S1 réservée", expected_version=0, replace_existing=True)
        call_command("import_review_bundle", str(args.next_bundle.resolve()))
    snapshot(args.snapshot)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
