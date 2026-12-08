"""Fixtures synthétiques du contrat requis ; jamais utilisées par l'importeur.

Les anciens exemples minimaux reçoivent des écritures fictives complètes.
Ce constructeur de tests ne constitue pas un convertisseur de fichiers réels.
"""

from collections import Counter, defaultdict
from decimal import Decimal
import hashlib
import json

from django.core.exceptions import ValidationError
from reconciliation_contract import control_identity, digest, entry_from_sage, snapshot
from reconciliation_contract.atlas_context import ATLAS_CONTEXT
from reconciliation_contract.odg import POLICY, identifier
from reconciliation_contract.odg_plan import CAPABILITY as PLAN_CAPABILITY, build_plan, population
from reconciliation_contract.ods_party import party_scope
from reconciliation_contract.sage_inventory import CAPABILITY, exclusion_policy, inventory_record


def complete_sage_from_controls(records):
    """Ajoute explicitement l'inventaire physique d'une fixture de contrôles."""
    if not any(r.get("type") == "sage_inventory" for r in records):
        entries = {e["ref"]: e for r in records if r.get("type") == "control" for e in r["data"]["entries"]}
        policy = records[0].setdefault("sage_exclusions", exclusion_policy())
        position = next(i for i, r in enumerate(records) if r.get("type") in ("proposal", "control") or "complete" in r)
        records[position:position] = [{"type": "sage_inventory", "data": inventory_record(e, policy)} for e in entries.values()]
    return current_contract(records)


def complete_accounted_controls(records):
    """Complète les preuves des nouvelles lignes comptabilisées d'un scénario valide."""
    from .campaigns import normalize_inventory
    current_contract(records)
    with party_scope(records[0].get("ods_party_policy") == "missing-equivalent-v1"):
        existing = {r["data"]["key"] for r in records if r.get("type") == "control"}
        sources = defaultdict(list)
        identities = {}
        for record in records:
            if record.get("type") == "inventory" and record["atlas"]["Statut BAP"] == "Comptabilisé":
                row = normalize_inventory(record["atlas"], extended=True)
                identity = control_identity(row)
                key = digest(identity)
                identities[key] = identity
                sources[key].append({k: v for k, v in row.items() if k not in (*ATLAS_CONTEXT.values(), "display_bap")})
        position = next((i for i, r in enumerate(records) if "complete" in r), len(records))
        records[position:position] = [{"type": "control", "data": snapshot(identities[key], rows, [],
            amount_field=records[0]["amount_field"], tolerance=records[0]["tolerance"])}
            for key, rows in sources.items() if key not in existing]
    if "complete" in records[-1]:
        controls = [r["data"] for r in records if r.get("type") == "control"]
        records[-1].update(control_count=len(controls), control_statuses=dict(Counter(r["status"] for r in controls)))
    return current_contract(records)


def current_contract(records):
    """Construit une fixture actuelle sans corriger ses preuves contradictoires."""
    from .campaigns import normalize_inventory
    header = records[0]
    if header.get("schema_version") not in (2, 3):
        return records
    legacy = header.get("schema_version") == 2
    complete_sage = legacy or not header.get("capabilities")
    if header.get("capabilities", []) not in ([], [CAPABILITY], [CAPABILITY, PLAN_CAPABILITY]):
        return records
    header.update(schema_version=3, controls_available=True, sage_amount_currency="EUR",
                  capabilities=[CAPABILITY, PLAN_CAPABILITY], odg_plan_version=1, odg_matching_policy=POLICY)
    header.setdefault("amount_field", "total_sage_charges")
    header.setdefault("tolerance", "0.01")
    policy = header.setdefault("sage_exclusions", exclusion_policy())
    if legacy:
        for record in records:
            rows = ([record["atlas"]] if record.get("type") == "inventory" else
                    record.get("atlas", []) if record.get("type") == "proposal" else [])
            for row in rows:
                for key, value in {"Code tiers SAGE": "", "Libellé ATLAS": "", "Devise": "EUR"}.items():
                    row.setdefault(key, value)
            if record.get("type") == "proposal":
                record["schema_version"] = 3
                proofs = [r for c in record.get("evidence", []) for r in c.get("rows", [])]
                for candidate in record.get("evidence", []):
                    for number, raw in enumerate(candidate.get("rows", []), 1):
                        stable = digest(raw)
                        raw.setdefault("Projet", record["project"])
                        raw.setdefault("Journal", "ACH")
                        raw.setdefault("N° de ligne comptable", str(int(stable[:8], 16) + number))
                        raw.setdefault("N° de ligne Analytique", "1")
                        raw.setdefault("Code Tiers - Tiers doc Orig", rows[0].get("Code tiers SAGE", ""))
                        raw.setdefault("Libellé pièce", rows[0].get("Libellé ATLAS", ""))
                        raw.setdefault("Devise", "EUR")
                        raw.setdefault("Charges (Dépenses)", str(Decimal(str(record.get("sage_total") or 0)) / max(1, len(proofs))))
                        raw.setdefault("entry_ref", entry_from_sage(raw)["ref"])
    with party_scope(header.get("ods_party_policy") == "missing-equivalent-v1"):
        atlas = []
        for record in records:
            if record.get("type") == "inventory":
                try:
                    atlas.append(normalize_inventory(record["atlas"], extended=True, ods_label_policy=header.get("ods_label_policy")))
                except ValidationError:
                    # Les fixtures de corruption restent invalides dans le flux.
                    pass
        sage = [r["data"] for r in records if r.get("type") == "sage_inventory"]
        if not sage and complete_sage:
            entries = {}
            for record in records:
                if record.get("type") == "control":
                    for entry in record["data"]["entries"]:
                        entries[entry["ref"]] = entry
                elif record.get("type") == "proposal":
                    for candidate in record.get("evidence", []):
                        for raw in candidate.get("rows", []):
                            entry = entry_from_sage(raw)
                            entries[entry["ref"]] = entry
            sage = [inventory_record(entry, policy) for entry in entries.values()]
            position = next((i for i, r in enumerate(records) if r.get("type") in ("proposal", "control") or "complete" in r), len(records))
            records[position:position] = [{"type": "sage_inventory", "data": r} for r in sage]
        if legacy:
            accounted, entries, identities = defaultdict(list), defaultdict(list), {}
            for row in atlas:
                if row["bap_status"] == "Comptabilisé":
                    identity = control_identity(row)
                    key = digest(identity)
                    identities[key] = identity
                    accounted[key].append({k: v for k, v in row.items() if k not in (*ATLAS_CONTEXT.values(), "display_bap")})
            for row in sage:
                key = row["control_key"]
                identities[key] = control_identity(row["entry"], sage=True)
                entries[key].append(row["entry"])
            position = next((i for i, r in enumerate(records) if "complete" in r), len(records))
            records[position:position] = [{"type": "control", "data": snapshot(identity, accounted[key], entries[key],
                                  amount_field=header["amount_field"], tolerance=header["tolerance"])}
                                 for key, identity in sorted(identities.items())]
        records[:] = [r for r in records if r.get("type") != "odg_plan"]
        codes = sorted({identifier(a.get("sage_third_party_code")) for a in atlas if population(a)} - {""})
        projects = sorted({a["project_code"] for a in atlas if population(a)})
        position = next((i for i, r in enumerate(records) if r.get("type") in ("proposal", "control") or "complete" in r), len(records))
        records[position:position] = [{"type": "odg_plan", "data": build_plan(project,
            [a for a in atlas if a["project_code"] == project], [r for r in sage if r["entry"]["project_code"] == project],
            codes, enabled=header["amount_field"] == "total_sage_charges")} for project in projects]
    if "complete" in records[-1]:
        footer = records[-1]
        footer["odg_plan_count"] = len(projects)
        footer["sage_inventory_count"] = len(sage)
        if legacy:
            controls = [r["data"] for r in records if r.get("type") == "control"]
            footer.update(control_count=len(controls), control_statuses=dict(Counter(r["status"] for r in controls)))
        content = "".join(json.dumps(r, ensure_ascii=False, allow_nan=False) + "\n" for r in records[:-1])
        footer["stream_sha256"] = hashlib.sha256(content.encode()).hexdigest()
    return records
