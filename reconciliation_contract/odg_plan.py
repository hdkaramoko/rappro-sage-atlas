"""Contrat des groupes initiaux ODG, indépendant de pandas et de Django."""

from collections import Counter

from . import STANDARD, control_identity, digest, money
from .odg import POLICY, TOLERANCE, atlas_id, group_result, is_odg, match_odg, normalized_rows, valid_candidates

CAPABILITY = "odg_initial_groups_v1"


def population(row):
    return row.get("bap_status") == "Comptabilisé" and is_odg(row)


def source_key(row):
    return digest(control_identity(row))


def residual_records(records, used, reserved):
    return [{"ref": r["entry"]["ref"], "record_id": r.get("record_id"),
             "eligible": r.get("eligible"), "exclusion_reason": r.get("exclusion_reason", ""),
             "reserved": r["entry"]["ref"] in reserved}
            for r in records if r["entry"]["ref"] not in used]


def static_constraints(atlas, records):
    """Protège les clés partagées, y compris avec une ligne Atlas non comptabilisée."""
    shared = {source_key(a) for a in atlas if not population(a)}
    shared.update(r["control_key"] for r in records if not is_odg(r["entry"], sage=True))
    protected = {atlas_id(a) for a in atlas if population(a) and source_key(a) in shared}
    keys = {source_key(a) for a in atlas if atlas_id(a) in protected}
    reserved = {r["entry"]["ref"] for r in records if is_odg(r["entry"], sage=True) and r["control_key"] in shared | keys}
    return protected, reserved


def canonical_inputs(atlas, records, codes, protected, reserved):
    """Trie les candidats entiers, y compris les concurrents non affectés."""
    fields = ("project_code", "fiscal_year", "source_id", "bap_status", "sage_document_number",
              "accounting_date", "sage_third_party_code", "sage_label", "total_sage_charges")
    a = [{**{k: row.get(k) for k in fields}, "source_key": source_key(row)}
         for row in atlas if population(row)]
    s = [r for r in records if is_odg(r["entry"], sage=True)]
    relevant_refs = {r["entry"]["ref"] for r in s}
    return {"atlas": sorted(a, key=lambda row: atlas_id(row)),
            "sage": sorted(s, key=lambda r: (r["entry"]["ref"], r.get("record_id", ""))),
            "atlas_codes": sorted(set(codes)), "protected_ids": sorted(map(list, protected)),
            "reserved_refs": sorted(set(reserved) & relevant_refs), "policy": POLICY}


def build_plan(project, atlas, records, codes, *, protected=None, reserved=None, enabled=True):
    if protected is None:
        protected, reserved = static_constraints(atlas, records)
    inputs = canonical_inputs(atlas, records, codes, protected, reserved)
    result = match_odg(inputs["atlas"], inputs["sage"], atlas_codes=codes,
                       protected_ids=protected, reserved_refs=reserved) if enabled else None
    used = {ref for g in result["matches"] for ref in g["sage_refs"]} if result else set()
    plan = {"project_code": project, "policy": POLICY, "enabled": enabled,
            "inputs_sha256": digest(inputs), "protected_ids": inputs["protected_ids"],
            "reserved_refs": inputs["reserved_refs"], "result": result,
            "sage_residuals": residual_records(inputs["sage"], used, reserved)}
    plan["signature"] = digest(plan)
    return plan


def validate_plan(plan, atlas, records, codes, *, enabled=True):
    """Contrôle références, conservation, montants et signature sans refaire la cascade."""
    if not isinstance(plan, dict) or plan.get("signature") != digest({k: v for k, v in plan.items() if k != "signature"}):
        raise ValueError("Signature du plan ODG incohérente")
    protected, reserved = static_constraints(atlas, records)
    inputs = canonical_inputs(atlas, records, codes, protected, reserved)
    if (plan.get("policy") != POLICY or type(plan.get("enabled")) is not bool or plan["enabled"] != enabled
            or plan.get("inputs_sha256") != digest(inputs)
            or plan.get("protected_ids") != inputs["protected_ids"]
            or plan.get("reserved_refs") != inputs["reserved_refs"]):
        raise ValueError("Entrées ou protections sources du plan ODG incohérentes")
    projects = {a["project_code"] for a in inputs["atlas"]}
    if projects != {plan.get("project_code")}:
        raise ValueError("Projet du plan ODG incohérent")
    if not enabled:
        if plan.get("result") is not None or plan.get("sage_residuals") != residual_records(inputs["sage"], set(), reserved):
            raise ValueError("Cascade ODG désactivée avec des groupes")
        return
    result = plan.get("result") or {}
    if (result.get("policy") != POLICY or result.get("atlas_count") != len(inputs["atlas"])
            or sorted(result.get("protected", [])) != inputs["protected_ids"]):
        raise ValueError("Population ou politique du résultat ODG incohérente")
    by_a = {atlas_id(a): a for a in inputs["atlas"]}
    by_s = {r["entry"]["ref"]: r for r in inputs["sage"]}
    left, right, aliases = normalized_rows(inputs["atlas"], inputs["sage"], atlas_codes=codes)
    if result.get("aliases") != aliases:
        raise ValueError("Contexte des alias ODG incohérent")
    normalized_a = {atlas_id(a): row for a, row in zip(inputs["atlas"], left)}
    normalized_s = {r["entry"]["ref"]: row for r, row in zip(inputs["sage"], right)}
    valid_a, valid_s = valid_candidates(inputs["atlas"], inputs["sage"], left, right)
    admissible_a = {atlas_id(inputs["atlas"][i]) for i in valid_a}
    admissible_s = {inputs["sage"][j]["entry"]["ref"] for j in valid_s}
    counts_s = Counter(r["entry"]["ref"] for r in inputs["sage"])
    consumed_a, consumed_s = [], []
    previous_stage = (0, 0)
    for group in result.get("matches", []):
        ids, refs = list(map(tuple, group["atlas_ids"])), group["sage_refs"]
        if not ids or not refs or set(ids) & protected or set(refs) & reserved:
            raise ValueError("Membres ODG absents ou protégés")
        if any(v not in by_a for v in ids) or any(v not in by_s for v in refs):
            raise ValueError("Référence ODG absente de l'inventaire")
        if group.get("policy") != POLICY or group.get("rule") not in ("ODG_R1", "ODG_R2", "ODG_R3"):
            raise ValueError("Règle ODG invalide")
        rule = group["rule"]
        fields = ("project", "year") + (("party", "label") if rule == "ODG_R1" else
                    ("document", "party") if rule == "ODG_R2" else ("document",))
        keys = {tuple(row[field] for field in fields) for row in
                [normalized_a[v] for v in ids] + [normalized_s[v] for v in refs]}
        stage = (int(rule[-1]), 0 if group.get("kind") == "GROUP" else 1)
        pending = set(by_a) - protected - set(consumed_a)
        available = set(by_s) - reserved - set(consumed_s)
        def key(row):
            return tuple(row[field] for field in fields)
        bucket = key(normalized_a[ids[0]])
        ai = {v for v in pending if key(normalized_a[v]) == bucket}
        sj = {v for v in available if key(normalized_s[v]) == bucket}
        if (stage < previous_stage or not set(ids) <= admissible_a or not sj <= admissible_s
                or not set(ids) <= pending or not set(refs) <= available):
            raise ValueError("Ordre de cascade, éligibilité ou affectation ODG incohérents")
        previous_stage = stage
        if group.get("kind") == "GROUP":
            if set(ids) != ai or set(refs) != sj:
                raise ValueError("Composition collective ODG incomplète")
        elif group.get("kind") == "INDIVIDUAL":
            candidates = {v: {r for r in sj if abs(normalized_a[v]["amount"] - normalized_s[r]["amount"]) <= TOLERANCE}
                          for v in ai & admissible_a}
            if (len(ids) != 1 or len(refs) != 1 or candidates.get(ids[0]) != set(refs)
                    or sum(refs[0] in values for values in candidates.values()) != 1):
                raise ValueError("Unicité individuelle ODG non démontrée")
        expected_identity = {"strategy": STANDARD, "parts": [plan["project_code"], by_a[ids[0]]["fiscal_year"],
            "GROUPE-ODG-R" + rule[-1] + "-" + digest([POLICY, sorted(ids), sorted(refs)])[:24].upper()]}
        if (len(keys) != 1 or rule == "ODG_R1" and not normalized_a[ids[0]]["label"]
                or group["identity"] != expected_identity
                or group.get("kind") not in ("GROUP", "INDIVIDUAL")
                or group["kind"] == "INDIVIDUAL" and (len(ids) != 1 or len(refs) != 1)
                or any(counts_s[ref] != 1 for ref in refs)):
            raise ValueError("Critères ou identité du groupe ODG incohérents")
        data = group_result(group, [by_a[v] for v in ids], [by_s[v] for v in refs])
        if (not data["auto_validated"] or group["key"] != digest(group["identity"])
                or money(group.get("atlas_total")) != sum(normalized_a[v]["amount"] for v in ids)
                or money(group.get("sage_total")) != sum(normalized_s[v]["amount"] for v in refs)):
            raise ValueError("Composition ou montants ODG incohérents")
        consumed_a.extend(ids)
        consumed_s.extend(refs)
    residual = list(map(tuple, result.get("unmatched", [])))
    claimed = consumed_a + residual + list(map(tuple, result.get("protected", [])))
    if Counter(claimed) != Counter(atlas_id(a) for a in inputs["atlas"]) or len(set(consumed_s)) != len(consumed_s):
        raise ValueError("Double affectation ou perte de périmètre ODG")
    stages, remaining = [], len(inputs["atlas"]) - len(protected)
    for rule in ("ODG_R1", "ODG_R2", "ODG_R3"):
        count = sum(len(g["atlas_ids"]) for g in result.get("matches", []) if g["rule"] == rule)
        remaining -= count
        stages.append({"rule": rule, "matched": count, "remaining": remaining})
    if result.get("stages") != stages:
        raise ValueError("Compteurs des étapes ODG incohérents")
    for trace in result.get("trace", []):
        if (tuple(trace["atlas_id"]) not in by_a or trace["rule"] not in ("ODG_R1", "ODG_R2", "ODG_R3")
                or trace["reason"] not in ("AMBIGUOUS", "NO_COMPATIBLE_GROUP_OR_ENTRY")
                or type(trace.get("candidate_count")) is not int or trace["candidate_count"] < 0):
            raise ValueError("Trace résiduelle ODG incohérente")
    expected = residual_records(inputs["sage"], set(consumed_s), reserved)
    if plan.get("sage_residuals") != expected:
        raise ValueError("Résiduels Sage ODG incohérents")
