from copy import deepcopy

import pytest

from reconciliation_contract import control_identity, digest
from reconciliation_contract.odg_plan import build_plan, canonical_inputs, validate_plan
from test_odg import atlas, record


def sources():
    a = [atlas(), atlas("B", "20")]
    s = [record("S1"), record("S2", "40", label="autre", document="ODG002")]
    for r in s:
        r["control_key"] = digest(control_identity(r["entry"], sage=True))
    return a, s


def test_plan_preserves_residuals_and_is_independent_of_source_order():
    a, s = sources()
    plan = build_plan("P", a, s, ["FOO"])
    assert plan == build_plan("P", a[::-1], s[::-1], ["FOO"])
    validate_plan(plan, a, s, ["FOO"])
    assert plan["result"]["unmatched"] == [["P", 2026, "B"]]
    assert [r["ref"] for r in plan["sage_residuals"]] == ["S2"]


def test_unselected_competitor_and_global_alias_context_invalidate_reuse():
    a, s = sources()
    plan = build_plan("P", a, s, ["FOO"])
    assert digest(canonical_inputs(a, s, ["FOO"], set(), {"S2"})) != plan["inputs_sha256"]
    assert digest(canonical_inputs(a, s, ["FOO"], set(), {"FAC-HORS-CASCADE"})) == plan["inputs_sha256"]
    with pytest.raises(ValueError, match="Entrées"):
        validate_plan(plan, a, s, ["FOO", "NAFOO"])


def test_signed_corruption_and_double_assignment_are_rejected():
    a, s = sources()
    plan = build_plan("P", a, s, ["FOO"])
    for mutate in [lambda p: p["result"]["matches"].append(deepcopy(p["result"]["matches"][0])),
                   lambda p: p["result"]["matches"][0]["sage_refs"].append("ABSENT"),
                   lambda p: p["sage_residuals"].clear()]:
        bad = deepcopy(plan)
        mutate(bad)
        bad["signature"] = digest({k: v for k, v in bad.items() if k != "signature"})
        with pytest.raises(ValueError):
            validate_plan(bad, a, s, ["FOO"])


def test_forged_partial_group_cannot_hide_ambiguous_competitor():
    a, s = sources()
    a[1]["total_sage_charges"] = "100"
    plan = build_plan("P", a, s[:1], ["FOO"])
    single = build_plan("P", a[:1], s[:1], ["FOO"])["result"]["matches"][0]
    plan["result"]["matches"] = [single]
    plan["result"]["unmatched"] = [["P", 2026, "B"]]
    plan["signature"] = digest({k: v for k, v in plan.items() if k != "signature"})
    with pytest.raises(ValueError, match="collective"):
        validate_plan(plan, a, s[:1], ["FOO"])


def test_disabled_cascade_keeps_every_sage_record_residual():
    a, s = sources()
    plan = build_plan("P", a, s, ["FOO"], enabled=False)
    assert plan["result"] is None
    assert len(plan["sage_residuals"]) == len(s)
    validate_plan(plan, a, s, ["FOO"], enabled=False)
    plan["sage_residuals"].clear()
    plan["signature"] = digest({k: v for k, v in plan.items() if k != "signature"})
    with pytest.raises(ValueError):
        validate_plan(plan, a, s, ["FOO"], enabled=False)
