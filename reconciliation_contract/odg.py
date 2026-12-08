"""Cascade des seules ODG comptabilisées, pure et sans ventilation individuelle."""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from decimal import Decimal

from . import STANDARD, digest, label, money, text, year_of

POLICY = "odg-accounted-cascade-v1"
TOLERANCE = Decimal("0.01")
ABSENT = "<TIERS_ABSENT_ODG>"
RISK_LABELS = {"PIECES_DIFFERENTES": "Le groupe réunit des numéros de pièce différents.",
               "TIERS_DIFFERENTS": "Les tiers Atlas et Sage diffèrent (règle R3).",
               "DATES_DIFFERENTES": "Les dates comptables du groupe diffèrent.",
               "JOURNAUX_DIFFERENTS": "Le groupe réunit plusieurs journaux Sage.",
               "SIGNES_MIXTES": "Le solde comprend une compensation de charges et d’avoirs.",
               "TOTAL_NUL": "Le montant total du groupe est nul."}


def identifier(value):
    return text(value).upper()


def is_odg(row, *, sage=False):
    document = row.get("document") if sage else row.get("sage_document_number")
    # Un préfixe ODS explicite reste toujours hors du périmètre ODG.
    doc = identifier(document)
    return doc.startswith("ODG") or (sage and not doc.startswith("ODS") and identifier(row.get("journal")) == "ODG")


def atlas_id(row):
    return (identifier(row.get("project_code")), row.get("fiscal_year"), str(row.get("source_id") or ""))


def normalized_rows(atlas, records, *, atlas_codes=None):
    """Normalisation unique pour le moteur et la validation du contrat exporté."""
    entries = [r["entry"] for r in records]
    codes = {identifier(p) for p in (atlas_codes if atlas_codes is not None else
             (a.get("sage_third_party_code") for a in atlas))}
    codes.discard("")
    aliases = {identifier(e.get("third_party")): identifier(e.get("third_party"))[2:]
               for e in entries if identifier(e.get("third_party")).startswith("NA")
               and identifier(e.get("third_party"))[2:] in codes
               and identifier(e.get("third_party")) not in codes}

    def party(value, sage=False):
        p = identifier(value)
        return ABSENT if p in ("", "NA") else aliases.get(p, p) if sage else p

    def row(source, sage=False):
        return {"project": identifier(source.get("project_code")), "year": source.get("fiscal_year"),
                "document": identifier(source.get("document") if sage else source.get("sage_document_number")),
                "party": party(source.get("third_party") if sage else source.get("sage_third_party_code"), sage),
                "label": label(source.get("label") if sage else source.get("sage_label")),
                "amount": money(source.get("amount") if sage else source.get("total_sage_charges"))}

    return [row(a) for a in atlas], [row(e, True) for e in entries], aliases


def valid_candidates(atlas, records, left, right):
    """Éligibilité et unicité identiques pour le moteur et le contrat."""
    entries = [r["entry"] for r in records]
    counts = Counter(atlas_id(a) for a in atlas)
    ref_counts = Counter(e["ref"] for e in entries)
    valid_a = {i for i, a in enumerate(atlas) if counts[atlas_id(a)] == 1 and atlas_id(a)[-1]
               and left[i]["project"] and left[i]["year"] is not None
               and year_of(a.get("accounting_date")) == left[i]["year"] and left[i]["amount"] is not None}
    valid_s = {j for j, e in enumerate(entries) if records[j].get("eligible", False)
               and e.get("identity_complete") and ref_counts[e["ref"]] == 1
               and right[j]["project"] and right[j]["year"] is not None
               and (identifier(e.get("journal")) not in ("ODS", "ODG")
                    or right[j]["document"][:3] == identifier(e.get("journal")))
               and year_of(e.get("date")) == right[j]["year"] and right[j]["amount"] is not None}
    return valid_a, valid_s


def match_odg(atlas, records, *, atlas_codes=None, reserved_refs=(), protected_ids=()):
    """Retourne groupes automatiques, résiduels et traces, sans muter les sources.

    Les clés exactes sont indexées ; les recours individuels utilisent un index
    de montants triés. Les réservations humaines sont exclues avant la cascade.
    Un groupe complet précède les individus, à chacun des trois niveaux.
    """
    atlas = [a for a in atlas if a.get("bap_status") == "Comptabilisé" and is_odg(a)]
    records = [r for r in records if is_odg(r["entry"], sage=True)]
    entries = [r["entry"] for r in records]
    left, right, aliases = normalized_rows(atlas, records, atlas_codes=atlas_codes)
    protected, reserved = set(map(tuple, protected_ids)), set(reserved_refs)
    pending = {i for i, a in enumerate(atlas) if atlas_id(a) not in protected}
    available = {j for j, e in enumerate(entries) if e["ref"] not in reserved}
    valid_a, valid_s = valid_candidates(atlas, records, left, right)
    matches, trace, stages = [], [], []

    def key(r, rule):
        prefix = (r["project"], r["year"])
        return prefix + ((r["party"], r["label"]) if rule == 1 else
                         (r["document"], r["party"]) if rule == 2 else (r["document"],))

    def total(ids, rows):
        return sum((rows[i]["amount"] for i in ids), Decimal(0))

    def consume(ai, sj, rule, kind):
        ai, sj = sorted(ai), sorted(sj)
        assert set(ai) <= pending and set(sj) <= available
        a_ids = sorted(atlas_id(atlas[i]) for i in ai)
        refs = sorted(entries[j]["ref"] for j in sj)
        identity = {"strategy": STANDARD, "parts": [left[ai[0]]["project"], left[ai[0]]["year"],
                    f"GROUPE-ODG-R{rule}-" + digest([POLICY, a_ids, refs])[:24].upper()]}
        risks = []
        for field, flag in (("document", "PIECES_DIFFERENTES"), ("party", "TIERS_DIFFERENTS")):
            if {left[i][field] for i in ai} != {right[j][field] for j in sj}:
                risks.append(flag)
        if {atlas[i].get("accounting_date") for i in ai} != {entries[j].get("date") for j in sj}:
            risks.append("DATES_DIFFERENTES")
        if len({entries[j].get("journal") for j in sj}) > 1:
            risks.append("JOURNAUX_DIFFERENTS")
        amounts = [left[i]["amount"] for i in ai]
        if min(amounts) < 0 < max(amounts):
            risks.append("SIGNES_MIXTES")
        if total(ai, left) == 0:
            risks.append("TOTAL_NUL")
        used_aliases = sorted({(identifier(entries[j].get("third_party")), right[j]["party"])
                               for j in sj if identifier(entries[j].get("third_party")) in aliases})
        matches.append({"policy": POLICY, "rule": f"ODG_R{rule}", "kind": kind,
                        "identity": identity, "key": digest(identity), "atlas_ids": [list(v) for v in a_ids],
                        "sage_refs": refs, "atlas_total": str(total(ai, left)),
                        "sage_total": str(total(sj, right)), "risks": risks,
                        "risk_labels": [RISK_LABELS[r] for r in risks],
                        "aliases": [{"source": p, "normalized": q} for p, q in used_aliases]})
        pending.difference_update(ai)
        available.difference_update(sj)

    for rule in (1, 2, 3):
        before = len(pending)
        ag, sg = defaultdict(list), defaultdict(list)
        for i in sorted(pending):
            ag[key(left[i], rule)].append(i)
        for j in sorted(available):
            sg[key(right[j], rule)].append(j)
        blocked = {k for k, v in sg.items() if not set(v) <= valid_s}
        for k, ai in ag.items():
            sj = sg.get(k, [])
            if (sj and set(ai) <= valid_a and k not in blocked and (rule != 1 or k[-1])
                    and abs(total(ai, left) - total(sj, right)) <= TOLERANCE):
                consume(ai, sj, rule, "GROUP")
        # Les montants sont indexés après consommation collective, par clé.
        indexes = {}
        for k, sj in sg.items():
            values = sorted((right[j]["amount"], j) for j in sj if j in available and j in valid_s)
            indexes[k] = ([v for v, _ in values], [j for _, j in values])
        candidates = {}
        for i in sorted(pending):
            k = key(left[i], rule)
            if i not in valid_a or k in blocked or rule == 1 and not k[-1]:
                candidates[i] = []
                continue
            amounts, positions = indexes.get(k, ([], []))
            value = left[i]["amount"]
            candidates[i] = positions[bisect_left(amounts, value - TOLERANCE):bisect_right(amounts, value + TOLERANCE)]
        owners = Counter(j for js in candidates.values() for j in js)
        for i, js in candidates.items():
            if len(js) == 1 and owners[js[0]] == 1:
                consume([i], js, rule, "INDIVIDUAL")
            else:
                trace.append({"atlas_id": list(atlas_id(atlas[i])), "rule": f"ODG_R{rule}",
                              "reason": "AMBIGUOUS" if js else "NO_COMPATIBLE_GROUP_OR_ENTRY",
                              "candidate_count": len(js)})
        stages.append({"rule": f"ODG_R{rule}", "matched": before - len(pending), "remaining": len(pending)})
    return {"policy": POLICY, "matches": matches, "stages": stages, "trace": trace,
            "unmatched": [list(atlas_id(atlas[i])) for i in sorted(pending)],
            "protected": [list(atlas_id(a)) for a in atlas if atlas_id(a) in protected],
            "aliases": aliases, "atlas_count": len(atlas)}


def group_result(group, sources, records, allocations=(), reasons=()):
    """Adapte uniquement les copies de calcul au contrôle collectif standard."""
    from .sage_inventory import consolidate

    identity = group["identity"]
    document = identity["parts"][2]
    issues = list(reasons)
    if any(a.get("validated") and a.get("current") and set(a.get("refs", ())) & set(group["sage_refs"])
           for a in allocations):
        issues.append("Écriture ODG déjà revendiquée par une confirmation")
    if sorted(list(atlas_id(a)) for a in sources) != sorted(group["atlas_ids"]):
        issues.append("Composition Atlas du groupe ODG modifiée")
    if sorted(r["entry"]["ref"] for r in records) != sorted(group["sage_refs"]):
        issues.append("Composition Sage du groupe ODG modifiée")
    if any(not is_odg(a) or a.get("bap_status") != "Comptabilisé" for a in sources):
        issues.append("Source hors du périmètre ODG comptabilisé")
    if any(not is_odg(r["entry"], sage=True) for r in records):
        issues.append("Écriture hors du périmètre ODG")
    projected_a = [{**a, "sage_document_number": document} for a in sources]
    projected_s = [{**r, "entry": {**r["entry"], "document": document, "journal": "ODG_CASCADE"}} for r in records]
    data = consolidate(identity, projected_a, projected_s, list(allocations),
                       amount_field="total_sage_charges", tolerance="0.01", scope_reasons=issues)
    data.pop("signature")
    data["odg"] = group
    return {**data, "signature": digest(data)}

