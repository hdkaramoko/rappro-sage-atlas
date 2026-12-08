"""Cas de sécurité de la cascade ODG, sans base ni fichiers volumineux."""

from copy import deepcopy

from reconciliation_contract.odg import match_odg


def atlas(id="A", amount="100", **kw):
    return dict(project_code="P", fiscal_year=2026, source_id=id, bap_status="Comptabilisé",
                sage_document_number="ODG001", accounting_date="2026-01-01",
                sage_third_party_code="FOO", sage_label="Mission été", total_sage_charges=amount, **kw)


def record(ref="S", amount="100", party="FOO", label="mission ete", document="ODG001", **kw):
    return {"eligible": True, "entry": dict(project_code="P", fiscal_year=2026, ref=ref,
            document=document, journal="ODG", date="2026-01-01", identity_complete=True,
            third_party=party, label=label, amount=amount, **kw)}


def test_collective_then_individual_residual_cascade_and_source_immutability():
    a = [atlas(), {**atlas("B", "50"), "sage_document_number": "ODG002", "sage_label": "Autre"},
         {**atlas("C", "30"), "sage_document_number": "ODG003", "sage_label": "Encore"}]
    s = [record("S1", "70", party="NAFOO"), record("S2", "30", party="NAFOO"),
         record("S3", "50", document="ODG002", label="Différent"),
         record("S4", "30", document="ODG003", label="Différent", party="BAR")]
    original = deepcopy((a, s))
    r = match_odg(a, s)
    assert [x["matched"] for x in r["stages"]] == [1, 1, 1]
    assert r["matches"][0]["sage_refs"] == ["S1", "S2"]
    assert r["matches"][0]["aliases"] == [{"source": "NAFOO", "normalized": "FOO"}]
    assert "TIERS_DIFFERENTS" in r["matches"][-1]["risks"]
    assert (a, s) == original
    assert not r["unmatched"]
    individual = match_odg([atlas(amount="70")], [record("1", "70"), record("2", "30")])
    assert individual["matches"][0]["kind"] == "INDIVIDUAL"


def test_duplicate_atlas_claims_remain_ambiguous_and_never_consume_same_entry():
    r = match_odg([atlas("A"), atlas("B")], [record()])
    assert not r["matches"]
    assert len(r["unmatched"]) == 2
    assert any(t["reason"] == "AMBIGUOUS" for t in r["trace"])


def test_na_names_preserved_missing_parties_equivalent_and_protection_respected():
    a = [{**atlas(), "sage_third_party_code": "NAIROBI_SERENA"}]
    r = match_odg(a, [record(party="NAIROBI_SERENA")])
    assert not r["aliases"]
    assert r["matches"][0]["rule"] == "ODG_R1"
    codes = ["FOO", "NAFOO"]
    assert not match_odg([{**atlas(), "sage_third_party_code": "NAFOO"}],
                         [record(party="NAFOO")], atlas_codes=codes)["aliases"]
    r = match_odg([{**atlas(), "sage_third_party_code": ""}], [record(party="NA")])
    assert r["matches"][0]["rule"] == "ODG_R1"
    assert not match_odg(a, [record()], protected_ids=[("P", 2026, "A")])["matches"]
    assert not match_odg([atlas()], [record()], reserved_refs=["S"])["matches"]


def test_signed_totals_are_valid_but_empty_evidence_and_duplicate_refs_are_not():
    r = match_odg([atlas(amount="80")], [record("1", "100"), record("2", "-20")])
    assert len(r["matches"]) == 1
    assert not match_odg([atlas(amount="0")], [])["matches"]
    assert not match_odg([atlas()], [record(), record()])["matches"]


def test_no_fuzzy_and_ods_are_untouched():
    r = match_odg([atlas()], [record(label="Mission etes")])
    assert r["matches"][0]["rule"] == "ODG_R2"
    assert not match_odg([{**atlas(), "sage_document_number": "ODS001"}], [record()])["matches"]
    assert not match_odg([atlas()], [record(document="ODS001")])["matches"]
