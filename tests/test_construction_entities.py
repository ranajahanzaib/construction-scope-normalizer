from itertools import pairwise

import joblib
import pytest
from scopeatlas.construction_entities import (
    ENTITY_TYPES,
    dictionary_candidates,
    resolve_candidates,
)
from scopeatlas.core import extract_entities
from scopeatlas.entity_tagger import EntityTagger, _decode


def test_dictionary_covers_all_construction_types_and_source_offsets():
    text = (
        "Replace existing roof covering with copper; install two heat pumps in "
        "three bedrooms of a commercial building with 4 stories and 6 dwelling units; "
        "electrical contractor."
    )
    entities = extract_entities(text)
    assert set(ENTITY_TYPES) <= {e["type"] for e in entities}
    for entity in entities:
        assert text[entity["start_char"] : entity["end_char"]] == entity["text"]
        assert entity["status"] == "candidate_unreviewed"
    counts = {
        e["type"]: e["normalized_value"]
        for e in entities
        if e["extraction_method"] == "dictionary_count"
    }
    assert counts == {"room": 3, "building_story": 4, "residential_unit": 6}


def test_context_preserves_negation_existing_and_conditional():
    entities = extract_entities(
        "No plumbing work; replace existing roof. If needed install a new boiler."
    )
    by_text = {e["text"]: e for e in entities}
    assert by_text["plumbing"]["negated"]
    assert by_text["roof"]["condition"] == "existing"
    assert by_text["boiler"]["condition"] == "conditional"
    assert not by_text["boiler"]["negated"]
    assert extract_entities("Possible roof repair")[0]["uncertain"]
    trailing = {e["text"]: e for e in extract_entities("Boiler if required; roof not included")}
    assert trailing["Boiler"]["condition"] == "conditional"
    assert trailing["roof"]["negated"]


def test_measurements_and_lexical_components_coexist_without_duplicate_counts():
    entities = extract_entities("Replace 6 windows and 3 stories with 20 ft. of pipe.")
    assert any(e["type"] == "quantity" and e["text"] == "6 windows" for e in entities)
    assert any(
        e["type"] == "building_component" and e["text"] == "windows" for e in entities
    )
    assert any(
        e["type"] == "building_story" and e["normalized_value"] == 3 for e in entities
    )
    assert not any(
        e["type"] == "quantity" and e["text"] == "3 stories" for e in entities
    )
    assert any(e["type"] == "length" and e["normalized_unit"] == "m" for e in entities)


def test_hybrid_conflicts_prefer_longer_spans_then_dictionary_on_ties():
    dictionary = dictionary_candidates("roof covering")
    model = {
        "type": "material",
        "text": "roof covering",
        "start_char": 0,
        "end_char": 13,
        "extraction_method": "token_classifier",
    }
    assert (
        resolve_candidates([], [model, *dictionary])[0]["type"] == "building_component"
    )
    longer = {**model, "text": "roof covering work", "end_char": 18}
    assert resolve_candidates([], [*dictionary, longer])[0]["type"] == "material"


def training_records():
    result = []
    for text, phrase, kind in [
        ("Install solar inverter", "solar inverter", "equipment"),
        ("Install rooftop economizer", "rooftop economizer", "equipment"),
        ("Repair rooftop economizer", "rooftop economizer", "equipment"),
        ("Repair solar inverter", "solar inverter", "equipment"),
        ("Replace roof membrane", "roof membrane", "building_component"),
        ("Install copper piping", "copper piping", "building_component"),
        ("Inspect the site", None, None),
        ("Visit the property", None, None),
    ]:
        spans = []
        if phrase:
            start = text.index(phrase)
            spans.append(
                {"start_char": start, "end_char": start + len(phrase), "type": kind}
            )
        result.append(
            {"text": text, "entities": spans, "annotation_status": "approved"}
        )
    return result


def test_optional_tagger_trains_round_trips_and_preserves_offsets(tmp_path):
    tagger = EntityTagger().fit(training_records())
    path = tmp_path / "tagger.joblib"
    joblib.dump(tagger, path)
    restored = joblib.load(path)
    text = "Install solar inverter"
    predicted = restored.predict(text, min_confidence=0)
    assert any(
        e["type"] == "equipment" and e["text"] == "solar inverter" for e in predicted
    )
    for e in predicted:
        assert text[e["start_char"] : e["end_char"]] == e["text"]
    hybrid = extract_entities(text, token_model=restored, min_confidence=0)
    assert hybrid
    novel = extract_entities(
        "Install rooftop economizer", token_model=restored, min_confidence=0
    )
    assert any(
        e["type"] == "equipment"
        and e["text"] == "rooftop economizer"
        and e["extraction_method"] == "token_classifier"
        for e in novel
    )
    assert restored.predict("") == []
    with pytest.raises(ValueError, match="threshold"):
        restored.predict(text, min_confidence=2)


def test_tagger_rejects_misaligned_overlapping_and_unapproved_spans():
    with pytest.raises(ValueError, match="boundaries"):
        EntityTagger().fit(
            [
                {
                    "text": "roof",
                    "entities": [
                        {"start_char": 1, "end_char": 4, "type": "building_component"}
                    ],
                }
            ]
        )
    span = {"start_char": 0, "end_char": 4, "type": "building_component"}
    with pytest.raises(ValueError, match="nonoverlapping"):
        EntityTagger().fit([{"text": "roof", "entities": [span, span]}])
    with pytest.raises(ValueError, match="approved"):
        EntityTagger().fit(
            [{"text": "roof", "entities": [span], "annotation_status": "draft"}]
        )
    with pytest.raises(ValueError, match="nonentity"):
        EntityTagger().fit([{"text": "roof", "entities": [span]}])


def test_bio_decoder_never_starts_with_inside_or_switches_inside_type():
    import numpy as np

    tags = ["O", "B-room", "I-room", "B-material", "I-material"]
    scores = np.array([[0, 1, 10, 0, 0], [0, 0, 10, 1, 20], [0, 0, 0, 1, 10]])
    decoded = [tags[i] for i in _decode(scores, tags)]
    assert not decoded[0].startswith("I-")
    for previous, current in pairwise(decoded):
        if current.startswith("I-"):
            assert previous in ("B-" + current[2:], current)
