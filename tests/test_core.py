import json

import pytest
from scopeatlas.core import (
    city_held_out_folds,
    classify_rules,
    extract_entities,
    load_taxonomy,
    normalize_text,
    redact_incidental_pii,
)
from scopeatlas.ingest import sources


def test_taxonomy_is_versioned_and_complete():
    taxonomy = load_taxonomy()
    assert taxonomy["taxonomy_version"] == "1.1.0"
    assert len({x["id"] for x in taxonomy["scopes"]}) == len(taxonomy["scopes"])
    assert "unknown" in taxonomy["lifecycle"]


def test_normalization_preserves_original_terms_while_expanding_abbreviations():
    assert (
        normalize_text("HVAC w/ approx. 500 sq. ft.")
        == "heating ventilation air conditioning with approximately 500 sq. ft."
    )


def test_rules_return_review_caveat_and_abstain_for_unseen_text():
    result = classify_rules("Replace existing roof and install solar panels")
    assert result["review_status"] == "unreviewed_heuristic"
    assert result["primary_scope"]["scope_id"] == "energy.solar"
    assert {x["scope_id"] for x in result["secondary_scopes"]} == {"envelope.roofing"}
    unknown = classify_rules("miscellaneous work")
    assert unknown["abstained"] and unknown["confidence_score"] == 0


def test_pii_redaction_and_entity_candidates_are_explicitly_unreviewed():
    text = redact_incidental_pii("Call 312-555-1212 or a@b.com for 220 sq ft work")
    assert "[REDACTED_PHONE]" in text and "[REDACTED_EMAIL]" in text
    entities = extract_entities(text)
    assert any(
        x["type"] == "area" and x["status"] == "candidate_unreviewed" for x in entities
    )


def test_entity_candidates_preserve_original_offsets_and_normalize_units():
    text = "Replace existing 1,250 sq. ft. roof; install 8 kW solar, 200 amp panel, 6 windows."
    entities = extract_entities(text)
    by_type = {entity["type"]: entity for entity in entities}
    area = by_type["area"]
    assert text[area["start_char"] : area["end_char"]] == area["text"]
    assert area["parsed_value"] == 1250
    assert area["normalized_unit"] == "m²"
    assert area["normalized_value"] == pytest.approx(116.1288)
    assert by_type["power"]["normalized_value"] == 8
    assert by_type["current"]["normalized_unit"] == "A"
    assert by_type["quantity"]["normalized_value"] == 6
    assert all(entity["status"] == "candidate_unreviewed" for entity in entities)


def test_entity_candidates_mark_negation_uncertainty_and_existing_context():
    text = "No work on existing 20 ft. pipe; possible 4 kW unit."
    entities = extract_entities(text)
    length, power = [e for e in entities if e["type"] in ("length", "power")]
    assert length["negated"] is True
    assert length["condition"] == "existing"
    assert length["normalized_value"] == pytest.approx(6.096)
    assert power["uncertain"] is True


def test_city_folds_exclude_exact_description_overlap():
    records = [
        {
            "record_id": "a1",
            "municipality_id": "city-a",
            "description": "Roof replacement",
            "project_group_id": "p1",
        },
        {
            "record_id": "a2",
            "municipality_id": "city-a",
            "description": "New electrical panel",
            "project_group_id": "shared-project",
        },
        {
            "record_id": "b1",
            "municipality_id": "city-b",
            "description": " roof   replacement ",
            "project_group_id": "p9",
        },
        {
            "record_id": "b2",
            "municipality_id": "city-b",
            "description": "Unrelated concrete foundation",
            "project_group_id": "shared-project",
        },
    ]
    city_a = next(
        f
        for f in city_held_out_folds(records)
        if f["held_out_municipality"] == "city-a"
    )
    assert city_a["test_record_ids"] == ["a1", "a2"]
    assert city_a["train_record_ids"] == ["b2"]
    assert city_a["excluded_overlap_record_ids"] == ["b1"]


def test_source_manifest_has_official_ids_and_descriptive_fields():
    configured = sources()
    assert {s["dataset_id"] for s in configured} == {
        "ydr8-5enu",
        "76t5-zqzr",
        "3syk-w9eu",
        "gwh9-jnip",
        "i98e-djp9",
        "rcm3-fn58",
        "rbx6-tga4",
        "permits",
    }
    assert all(
        s["url"].startswith("https://") and s["description_fields"] for s in configured
    )


def test_weak_label_is_not_accepted_as_training_truth(tmp_path):
    from scopeatlas.cli import main

    annotations = tmp_path / "weak.jsonl"
    annotations.write_text(
        json.dumps(
            {
                "description": "roof replacement",
                "scope_id": "envelope.roofing",
                "annotation_status": "weak",
            }
        )
        + "\n"
    )
    import sys

    old = sys.argv
    sys.argv = [
        "scopeatlas",
        "train",
        str(annotations),
        "--output",
        str(tmp_path / "model.joblib"),
    ]
    try:
        with pytest.raises(SystemExit, match="approved human annotations"):
            main()
    finally:
        sys.argv = old


def test_parquet_round_trip_for_canonical_records(tmp_path):
    from scopeatlas.cli import rows, write_rows

    record = {
        "record_id": "abc",
        "municipality_id": "seattle-wa",
        "original_description": "Roof replacement",
    }
    target = tmp_path / "records.parquet"
    write_rows(target, [record])
    assert rows(target) == [record]
