import json
import sys

import pytest
from scopeatlas.cli import main
from scopeatlas.core import canonicalize, classify_rules
from scopeatlas.preprocessing import (
    normalize_text,
    normalize_with_offsets,
    original_span,
)
from scopeatlas.weak_supervision import WeakSupervisor


def source_for(text):
    return canonicalize(
        {"id": "1", "description": text},
        {
            "id": "test",
            "id_field": "id",
            "description_fields": ["description"],
            "municipality_id": "city",
            "url": "https://example.org",
            "record_granularity": "permit",
        },
        "2026-01-01T00:00:00Z",
    )


def test_contextual_abbreviations_and_noise():
    assert (
        normalize_text("New ELEC PLBG MECH work")
        == "new electrical plumbing mechanical work"
    )
    assert (
        normalize_text("ALT to kitchen; new SFR with ADU")
        == "alteration to kitchen new single family residence with accessory dwelling unit"
    )
    assert normalize_text("ALT route and SF zoning") == "alt route and sf zoning"
    assert (
        normalize_text("500 SF e1ectrical and plubming replacment")
        == "500 square feet electrical and plumbing replacement"
    )
    assert normalize_text("ALT") == "alt"


def test_offsets_survive_expansion_unicode_removal_and_deduplication():
    original = "Scope of work: New ELEC work; permit no. 12345 at 123 Main St; cafe\u0301 roof roof"
    normalized = normalize_with_offsets(original)
    assert len(normalized["text"]) == len(normalized["offsets"])
    assert "12345" not in normalized["text"] and "main" not in normalized["text"]
    assert "café" in normalized["text"]
    for term, expected in [
        ("electrical", "ELEC"),
        ("café", "cafe\u0301"),
        ("roof", "roof"),
    ]:
        start = normalized["text"].index(term)
        a, b = original_span(normalized["offsets"], start, start + len(term))
        assert original[a:b] == expected
    assert normalized["removed"]
    with pytest.raises(ValueError):
        original_span(normalized["offsets"], 0, 0)


def test_redaction_preserves_source_offsets():
    original = "Call 312-555-1212 or a@b.com; replace roof"
    normalized = normalize_with_offsets(original)
    assert "312" not in normalized["text"] and "a@b.com" not in normalized["text"]
    start = normalized["text"].index("roof")
    a, b = original_span(normalized["offsets"], start, start + 4)
    assert original[a:b] == "roof"
    assert len(normalized["removed"]) == 2


def test_negation_and_multi_scope_evidence_use_original_offsets():
    original = "Permit no. 1234: replace roof and no plumbing; install ELEC panel"
    result = classify_rules(original)
    spans = result["evidence_spans"]
    assert any(s["scope_id"] == "systems.plumbing" and s["negated"] for s in spans)
    assert any(s["scope_id"] == "envelope.roofing" and not s["negated"] for s in spans)
    assert any(
        s["scope_id"] == "systems.electrical" and not s["negated"] for s in spans
    )
    assert all(original[s["start_char"] : s["end_char"]] for s in spans)
    assert "systems.plumbing" not in {
        result["primary_scope"]["scope_id"],
        *(s["scope_id"] for s in result["secondary_scopes"]),
    }
    assert len(result["scope_segments"]) == 3


def test_weak_rules_do_not_vote_for_negated_work_or_source_types():
    record = {
        "original_description": "No plumbing",
        "municipality_id": "austin-tx",
        "source_permit_type": "Plumbing Permit",
    }
    label = WeakSupervisor().label(record)
    assert label["status"] == "abstained"
    assert any(item.get("reason") == "negated" for item in label["abstentions"])
    label = WeakSupervisor().label(
        {"original_description": "Replace roof and no plumbing"}
    )
    assert label["scope_id"] == "envelope.roofing"


@pytest.mark.parametrize("separator", [". ", ", ", " but ", "; "])
def test_negation_does_not_cross_new_work_clause(separator):
    result = classify_rules("No plumbing" + separator + "install roof")
    assert result["primary_scope"]["scope_id"] == "envelope.roofing"
    assert any(
        s["scope_id"] == "systems.plumbing" and s["negated"]
        for s in result["evidence_spans"]
    )


def test_ingestion_and_cli_publish_mapping(tmp_path, monkeypatch):
    row = source_for("New ELEC work")
    assert row["processed_description"] == "new electrical work"
    assert len(row["normalization"]["offsets"]) == len(row["processed_description"])
    source, output = tmp_path / "input.jsonl", tmp_path / "output.jsonl"
    source.write_text(json.dumps({"original_description": "Replace PLBG work"}) + "\n")
    monkeypatch.setattr(
        sys, "argv", ["scopeatlas", "preprocess", str(source), "--output", str(output)]
    )
    main()
    result = json.loads(output.read_text())
    assert result["processed_description"] == "replace plumbing work"
    assert result["normalization"]["version"] == "1.0.0"
    assert len(result["normalization"]["offsets"]) == len(
        result["processed_description"]
    )
