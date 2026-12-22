"""Audit en flux des destinations varchar, sans Django, SQL ni réécriture source."""
import argparse
import ast
from collections import Counter
import hashlib
import json
from pathlib import Path
from time import perf_counter


def model_limits(path):
    result = {}
    for node in ast.parse(path.read_text(encoding="utf-8-sig")).body:
        if not isinstance(node, ast.ClassDef):
            continue
        fields = {}
        for field in node.body:
            if isinstance(field, ast.Assign) and isinstance(field.value, ast.Call):
                function = field.value.func
                if isinstance(function, ast.Attribute) and function.attr == "CharField":
                    for keyword in field.value.keywords:
                        if keyword.arg == "max_length":
                            fields[field.targets[0].id] = ast.literal_eval(keyword.value)
        result[node.name] = fields
    return result


def audit(source, output):
    root = Path(__file__).resolve().parents[1]
    app = root / "app-suivi-reconciliation"
    limits = model_limits(app / "reconciliation/models.py")
    limits.update(model_limits(app / "projects/models.py"))
    mapping = next(ast.literal_eval(node.value) for node in ast.parse(
        (app / "imports_app/services.py").read_text(encoding="utf-8-sig")).body
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "NEW_COLUMN_MAP" for t in node.targets))
    stats, counts, sha = {}, Counter(), hashlib.sha256()
    started = perf_counter()

    def check(model, field, value, number, project=None, identifier=None, origin=None):
        maximum = limits.get(model, {}).get(field)
        if maximum is None:
            return
        key = f"{model}.{field}"
        row = stats.setdefault(key, {"limit": maximum, "maximum_observed": 0, "occurrences": 0,
                                    "exceedances": 0, "examples": []})
        size = len(str(value or "").strip())
        row["occurrences"] += 1
        row["maximum_observed"] = max(row["maximum_observed"], size)
        if size > maximum:
            row["exceedances"] += 1
            if len(row["examples"]) < 5:
                row["examples"].append({"line": number, "project": project, "id": identifier,
                                        "length": size, "source": origin or field, "offset": offset})

    def fields(model, data, number):
        for field in limits.get(model, {}):
            if field in data:
                check(model, field, data[field], number, data.get("project_code"), data.get("source_id"))

    with source.open("rb") as stream:
        for number, raw in enumerate(stream, 1):
            offset = stream.tell() - len(raw)
            sha.update(raw)
            payload = json.loads(raw)
            kind = payload.get("type", "footer")
            counts[kind] += 1
            if kind == "campaign":
                fields("Campaign", payload, number)
                for code, values in payload.get("project_departments", {}).items():
                    fields("CampaignDepartment", {"project_code": code, **values}, number)
                for code in payload.get("matrix_projects", []):
                    check("Project", "code", code, number, code)
            if kind in ("inventory", "proposal"):
                rows = [payload["atlas"]] if kind == "inventory" else payload.get("atlas", [])
                if kind == "proposal":
                    fields("ReviewGroup", payload, number)
                for row in rows:
                    project, identifier = row.get("Code projet"), row.get("Id")
                    check("Project", "code", str(project or "").upper(), number, project, identifier, "Code projet")
                    for column, field in mapping.items():
                        # Les champs descriptifs d'inventaire sont stockés en JSON,
                        # les propositions seuls alimentent la projection transaction.
                        if kind == "proposal":
                            check("ReconciliationTransaction", field, row.get(column), number, project, identifier, column)
                    for model in ("CampaignInventory", "ReconciliationTransaction") if kind == "proposal" else ("CampaignInventory",):
                        for column, field in (("Code projet", "project_code"), ("Id", "source_id")):
                            check(model, field, row.get(column), number, project, identifier, column)
                        key = f"{str(project or '').strip().upper()}::{row.get('Année')}::{str(identifier or '').strip().upper()}"
                        check(model, "business_key", key, number, project, identifier, "clé construite")
                    if kind == "proposal":
                        check("ReconciliationTransaction", "label", row.get("Libellé ATLAS"), number, project, identifier, "Libellé ATLAS (alias construit)")
                        check("ReconciliationTransaction", "reference", identifier, number, project, identifier, "Id (alias construit)")
                        check("ReconciliationTransaction", "atlas_status_source", row.get("Statut BAP"), number, project, identifier, "Statut BAP (alias construit)")
            elif kind == "sage_inventory":
                entry = payload.get("data", {}).get("entry", {})
                fields("CampaignSageEntry", entry, number)
                check("Project", "code", entry.get("project_code"), number, entry.get("project_code"))
                fields("CampaignSageEntry", payload.get("data", {}), number)
            elif kind == "bap_history":
                fields("CampaignBapHistory", payload.get("data", {}), number)
            elif kind == "control":
                data = payload.get("data", {})
                identity = data.get("identity", {})
                fields("CampaignGlobalControl", {**data, "project_code": (identity.get("parts") or [None])[0],
                                                  "strategy": identity.get("strategy")}, number)
            elif kind == "odg_plan":
                fields("CampaignOdgPlan", payload.get("data", {}), number)
            if number % 250000 == 0:
                print(f"Audit : {number} lignes, {perf_counter() - started:.1f} s", flush=True)
    result = {"source": str(source), "size": source.stat().st_size, "sha256": sha.hexdigest(),
              "lines": number, "counts": dict(counts), "seconds": perf_counter() - started,
              "fields": stats, "scope": "Destinations varchar du flux et alias construits ; hors données historiques et schéma distant non accessibles"}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in stats.items() if value["exceedances"]}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    audit(arguments.source, arguments.output)
