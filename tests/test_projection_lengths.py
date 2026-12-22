"""Limites de projection et absence de publication d'un flux incompatible."""
import pytest
from reconciliation_contract.projection_lengths import validate_projection_text
from reconciliation.exporters.review import export_review_bundle
from reconciliation.matching import match_reconciliations
from matching_helpers import frames, atlas_row
from reconciliation import config


@pytest.mark.parametrize("length,accepted", [(255, True), (256, False)])
def test_label_boundary_and_preservation_of_long_budget_identifiers(length, accepted):
    raw = {"Id": "I", "Libellé ATLAS": "L" * length, "Code ligne budgétaire": "X" * 313}
    before = raw.copy()
    if accepted:
        validate_projection_text(raw, number=3)
    else:
        with pytest.raises(ValueError, match="champ label.*256.*255"):
            validate_projection_text(raw, number=3)
    assert raw == before


def test_invalid_generator_input_does_not_replace_previous_bundle(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PIECE_COHERENCE", {"enabled": False, "mode": "DIAGNOSTIC"})
    atlas, sage = frames([atlas_row(**{"Libellé ATLAS": "L" * 256})])
    result = match_reconciliations(atlas, sage)
    target = tmp_path / "previous.jsonl"
    target.write_bytes(b"previous")
    with pytest.raises(ValueError, match="champ label.*256.*255"):
        export_review_bundle(atlas, sage, result, target)
    assert target.read_bytes() == b"previous"
