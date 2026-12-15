import json

import numpy as np
import pytest
from scopeatlas.evaluation import (
    AbstentionPolicy,
    Calibrator,
    NoveltyDetector,
    evaluate_predictions,
    validate_partitions,
)
from scopeatlas.evaluation_metrics import (
    calibration_metrics,
    classification_metrics,
    entity_metrics,
    generalization_gap,
    grouped_bootstrap,
    novelty_metrics,
)

ROOF = "envelope.roofing"
SOLAR = "energy.solar"


def fixture_records():
    def row(rid, split, city, text, label, probs, embedding, **extra):
        return {
            "record_id": rid,
            "split": split,
            "municipality_id": city,
            "text": text,
            "true_labels": [label],
            "probabilities": {ROOF: probs, SOLAR: 1 - probs},
            "embedding": embedding,
            "project_group_id": rid,
            **extra,
        }

    return [
        row("t1", "train", "a", "roof shingles", ROOF, 0.9, [1, 0]),
        row("t2", "train", "a", "solar panels", SOLAR, 0.1, [0, 1]),
        row("v1", "validation", "b", "roof membrane", ROOF, 0.7, [1, 0]),
        row("v2", "validation", "b", "solar inverter", SOLAR, 0.3, [0, 1]),
        row("v3", "validation", "b", "roof flashing", ROOF, 0.8, [1, 0]),
        row("v4", "validation", "b", "solar arrays", SOLAR, 0.2, [0, 1]),
        row(
            "e1",
            "test",
            "c",
            "roof repair",
            ROOF,
            0.8,
            [1, 0],
            is_ood=False,
            ensemble_probabilities=[{ROOF: 0.8, SOLAR: 0.2}, {ROOF: 0.6, SOLAR: 0.4}],
        ),
        row("e2", "test", "c", "solar replacement", SOLAR, 0.2, [0, 1], is_ood=False),
        row(
            "e3",
            "test",
            "c",
            "unfamiliar heavy machinery",
            "outside",
            0.5,
            [-1, -1],
            is_ood=True,
        ),
    ]


@pytest.mark.parametrize("method", ["none", "temperature", "sigmoid", "isotonic"])
def test_calibration_and_evaluation_methods(method):
    report = evaluate_predictions(
        fixture_records(), calibration=method, held_out_city="c", bootstrap_repeats=30
    )
    assert report["partition_counts"]["test"] == 3
    assert report["classification"]["accuracy"] == 1
    assert report["classification"]["hierarchical"]["f1"] == 1
    assert report["excluded_classification_n"] == 1
    assert report["calibration_metrics"]["calibrated"]["n"] == 2
    assert report["novelty_metrics"]["entropy"]["auroc"] == 1
    assert report["decisions"][2]["status"] == "possible_out_of_taxonomy"
    json.dumps(report, allow_nan=False)


def test_calibration_and_novelty_fit_never_receive_test_records(monkeypatch):
    records = fixture_records()
    seen = {}
    fit = Calibrator.fit
    novelty_fit = NoveltyDetector.fit

    def record_fit(self, p, y):
        seen["calibration"] = (p.copy(), y.copy())
        return fit(self, p, y)

    def record_novelty(self, train, classes):
        seen["novelty"] = [r["record_id"] for r in train]
        return novelty_fit(self, train, classes)

    monkeypatch.setattr(Calibrator, "fit", record_fit)
    monkeypatch.setattr(NoveltyDetector, "fit", record_novelty)
    evaluate_predictions(records, held_out_city="c", bootstrap_repeats=10)
    assert len(seen["calibration"][0]) == 4
    assert seen["novelty"] == ["t1", "t2"]
    assert np.allclose(seen["calibration"][0][:, 0], [0.3, 0.7, 0.2, 0.8])


def test_partition_guards_reject_city_and_project_leakage():
    records = fixture_records()
    records[0]["municipality_id"] = "c"
    with pytest.raises(ValueError, match="Held-out"):
        validate_partitions(records, "c")
    records = fixture_records()
    records[1]["project_group_id"] = records[0]["project_group_id"]
    records[1]["municipality_id"] = records[0]["municipality_id"]
    records[1]["split"] = "validation"
    with pytest.raises(ValueError, match="Related"):
        validate_partitions(records)
    records = fixture_records()
    records[0]["text"] = records[-1]["text"]
    with pytest.raises(ValueError, match="Related"):
        validate_partitions(records)


def test_policy_covers_all_statuses():
    policy = AbstentionPolicy()
    base = {
        "centroid_distance": None,
        "unsupported_terms": 0,
        "ensemble_disagreement": None,
    }
    text = {"text": "replace old roof"}
    assert policy.decide({"text": ""}, [0.9, 0.1], base) == "insufficient_description"
    assert (
        policy.decide({**text, "conflicting_evidence": True}, [0.9, 0.1], base)
        == "conflicting_evidence"
    )
    assert (
        policy.decide(text, [0.9, 0.1], {**base, "centroid_distance": 0.8})
        == "possible_out_of_taxonomy"
    )
    assert (
        policy.decide(text, [0.9, 0.1], {**base, "unsupported_terms": 0.9})
        == "unfamiliar_terminology"
    )
    assert policy.decide(text, [0.51, 0.49], base) == "ambiguous_classification"
    assert policy.decide(text, [0.7, 0.3], base) == "human_review_required"
    assert policy.decide(text, [0.9, 0.1], base) == "confident_classification"
    with pytest.raises(ValueError):
        AbstentionPolicy(confidence=2)


def test_metrics_handle_multilabel_hierarchy_and_entities():
    metrics = classification_metrics(
        [["a", "b"], ["b"]],
        [["a"], ["b"]],
        ["a", "b"],
        {"a": "root", "b": "root", "root": None},
    )
    assert metrics["exact_match"] == 0.5
    assert metrics["hamming_loss"] == 0.25
    assert metrics["hierarchical"]["f1"] > 0
    actual = [
        {
            "start_char": 0,
            "end_char": 5,
            "type": "area",
            "normalized_value": 2,
            "normalized_unit": "m²",
        }
    ]
    guessed = [
        {
            "start_char": 1,
            "end_char": 5,
            "type": "area",
            "normalized_value": 2,
            "normalized_unit": "m²",
        }
    ]
    entities = entity_metrics([actual], [guessed])
    assert entities["exact_span"]["f1"] == 0
    assert entities["relaxed_span"]["f1"] == 1
    assert entities["quantity_accuracy"] == entities["unit_normalization_accuracy"] == 1


def test_calibration_curves_and_grouped_intervals():
    metrics = calibration_metrics(
        [[0.9, 0.1], [0.2, 0.8], [0.5, 0.5]], ["a", "b", "b"], ["a", "b"]
    )
    assert metrics["risk_coverage"][-1]["coverage"] == 1
    assert sum(b["n"] for b in metrics["reliability"]) == 3
    assert metrics["nll"] > 0
    args = ([["a"], ["b"], ["a"]], [["a"], ["a"], ["a"]], ["x", "y", "y"], ["a", "b"])
    assert grouped_bootstrap(*args, repeats=50) == grouped_bootstrap(*args, repeats=50)
    assert (
        grouped_bootstrap(*args[:2], [None, "x", "y"], args[3])["status"]
        == "unavailable"
    )
    assert novelty_metrics([False, True], [0.1, 0.9])["fpr_at_recall"] == 0
    assert novelty_metrics([False], [0.1])["status"] == "unavailable"


def test_gap_requires_comparable_protocols():
    report = {
        "evaluation_role": "in-domain",
        "protocol": "p",
        "taxonomy_version": "v",
        "classes": ["a", "b"],
        "calibration": "none",
        "classification": {"macro_f1": 0.8},
    }
    other = {
        **report,
        "evaluation_role": "held-out-city",
        "classification": {"macro_f1": 0.6},
    }
    assert generalization_gap(report, other)["gap"] == pytest.approx(0.2)
    assert (
        generalization_gap(report, {**other, "protocol": "q"})["status"]
        == "unavailable"
    )


def test_invalid_probabilities_and_missing_validation_are_rejected():
    records = fixture_records()
    records[-1]["probabilities"][ROOF] = 2
    with pytest.raises(ValueError, match="probabilities"):
        evaluate_predictions(records, bootstrap_repeats=2)
    records = [r for r in fixture_records() if r["split"] != "validation"]
    with pytest.raises(ValueError, match="validation"):
        evaluate_predictions(records, bootstrap_repeats=2)
    with pytest.raises(ValueError, match="positive and negative"):
        Calibrator("sigmoid").fit([[0.8, 0.2], [0.7, 0.3]], [0, 0])
