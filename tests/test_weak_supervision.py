import json
import sys

import pytest
from scopeatlas.cli import main
from scopeatlas.weak_supervision import (
    DEFAULT_CONFIG,
    WeakSupervisor,
    label_records,
    labeling_report,
    load_config,
)


def record(description="", city="austin-tx", permit=None, **extra):
    return {
        "record_id": "r1",
        "municipality_id": city,
        "original_description": description,
        "source_classifications": {"permit_type": [permit] if permit else []},
        **extra,
    }


def test_crosswalk_is_exact_city_scoped_and_preserves_provenance():
    supervisor = WeakSupervisor()
    result = supervisor.label(record(permit="Electrical Permit"))
    assert result["scope_id"] == "systems.electrical"
    assert result["review_status"] == "unreviewed_weak"
    assert result["votes"] == [
        {
            "rule_id": "austin-electrical-permit",
            "kind": "crosswalk",
            "scope_id": "systems.electrical",
            "field": "permit_type",
            "evidence": "Electrical Permit",
        }
    ]
    assert len(result["config_sha256"]) == 64
    assert (
        supervisor.label(record(city="seattle-wa", permit="Electrical Permit"))[
            "status"
        ]
        == "abstained"
    )
    assert (
        supervisor.label(record(permit="Electrical Permit Revision"))["status"]
        == "abstained"
    )


def test_keywords_conflicts_and_abstentions():
    supervisor = WeakSupervisor()
    specific = supervisor.label(record("Kitchen remodel"))
    assert specific["scope_id"] == "renovation.kitchen"
    assert {vote["scope_id"] for vote in specific["votes"]} == {"renovation.kitchen"}
    conflict = supervisor.label(record("Roof replacement", permit="Electrical Permit"))
    assert conflict["status"] == "conflict" and conflict["scope_id"] is None
    assert {vote["scope_id"] for vote in conflict["votes"]} == {
        "envelope.roofing",
        "systems.electrical",
    }
    abstain = supervisor.label(record("No work on roof", permit="Electrical Permit"))
    assert abstain["status"] == "abstained"
    assert abstain["votes"] == [] and abstain["abstentions"]
    assert supervisor.label(record("Unspecified work"))["status"] == "abstained"
    assert supervisor.label(record("Roof and plumbing"))["status"] == "conflict"


def test_configurable_rules_and_validation(tmp_path):
    config = load_config()
    config["use_taxonomy_phrases"] = False
    config["keyword_rules"] = [
        {"id": "custom", "scope_id": "site.driveway", "phrases": ["drive approach"]}
    ]
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    supervisor = WeakSupervisor(load_config(path))
    assert supervisor.label(record("New drive approach"))["scope_id"] == "site.driveway"
    assert supervisor.label(record("roof"))["status"] == "abstained"
    config["keyword_rules"][0]["scope_id"] = "missing"
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError, match="unknown scope"):
        load_config(path)
    config = json.loads(DEFAULT_CONFIG.read_text())
    config["crosswalks"][0]["id"] = config["crosswalks"][1]["id"]
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError, match="unique"):
        load_config(path)


@pytest.mark.parametrize(
    "marker",
    [
        {"annotation_status": "approved"},
        {"annotation_status": "draft"},
        {"annotation_status": "adjudicated"},
        {"reviewer_id": "person"},
        {"scope_id": "systems.plumbing"},
        {"weak_label": {}},
        {"gold_label": {}},
    ],
)
def test_reviewed_and_previous_weak_records_are_rejected(marker):
    with pytest.raises(ValueError, match="canonical records"):
        WeakSupervisor().label(record(**marker))


def test_coverage_quality_and_separate_gold():
    rows = [
        record("roof", record_id="a"),
        record("plumbing", record_id="b"),
        record("no work on roof", record_id="c"),
        record("roof and plumbing", record_id="d"),
    ]
    labeled = label_records(rows, WeakSupervisor())
    assert all("annotation_status" not in row for row in labeled)
    gold = [
        {
            "record_id": "a",
            "scope_id": "envelope.roofing",
            "annotation_status": "approved",
            "reviewer_id": "r",
        },
        {
            "record_id": "b",
            "scope_id": "systems.electrical",
            "annotation_status": "adjudicated",
            "reviewer_id": "r",
        },
        {
            "record_id": "c",
            "scope_id": "envelope.roofing",
            "annotation_status": "approved",
            "reviewer_id": "r",
        },
        {
            "record_id": "z",
            "scope_id": "systems.plumbing",
            "annotation_status": "approved",
            "reviewer_id": "r",
        },
    ]
    report = labeling_report(labeled, gold)
    assert (report["labeled"], report["conflicts"], report["abstained"]) == (2, 1, 1)
    assert report["coverage"] == 0.5
    evaluation = report["human_evaluation"]
    assert evaluation["matched"] == 3 and evaluation["unmatched_gold"] == 1
    assert evaluation["accuracy_when_labeled"] == 0.5
    assert evaluation["per_scope"]["envelope.roofing"]["recall"] == 0.5
    assert evaluation["per_rule"]["taxonomy:envelope.roofing"]["precision"] == 1
    with pytest.raises(ValueError, match="human annotations"):
        labeling_report(labeled, [{"annotation_status": "weak", "reviewer_id": "r"}])
    with pytest.raises(ValueError, match="weak labels"):
        labeling_report(labeled, [{**gold[0], "weak_label": {}}])
    with pytest.raises(ValueError, match="unique"):
        labeling_report(labeled, gold + [gold[0]])


def test_cli_writes_separate_report_and_protects_gold(tmp_path, monkeypatch):
    source = tmp_path / "source.jsonl"
    gold = tmp_path / "gold.jsonl"
    output = tmp_path / "weak.jsonl"
    report = tmp_path / "report.json"
    source.write_text(json.dumps(record("roof")) + "\n")
    gold.write_text(
        json.dumps(
            {
                "record_id": "r1",
                "scope_id": "envelope.roofing",
                "annotation_status": "approved",
                "reviewer_id": "r",
            }
        )
        + "\n"
    )
    original = gold.read_bytes()
    args = [
        "scopeatlas",
        "weak-label",
        str(source),
        "--output",
        str(output),
        "--report",
        str(report),
        "--gold",
        str(gold),
    ]
    monkeypatch.setattr(sys, "argv", args)
    main()
    assert (
        json.loads(output.read_text())["weak_label"]["scope_id"] == "envelope.roofing"
    )
    assert (
        json.loads(report.read_text())["human_evaluation"]["accuracy_when_labeled"] == 1
    )
    assert gold.read_bytes() == original
    monkeypatch.setattr(
        sys, "argv", ["scopeatlas", "weak-label", str(source), "--output", str(gold)]
    )
    with pytest.raises(SystemExit, match="overwrite human"):
        main()
    monkeypatch.setattr(
        sys, "argv", ["scopeatlas", "weak-label", str(source), "--output", str(source)]
    )
    with pytest.raises(SystemExit, match="distinct"):
        main()


@pytest.mark.parametrize("command", ["train", "evaluate"])
def test_training_and_evaluation_reject_weak_outputs_even_if_marked_approved(
    tmp_path, monkeypatch, command
):
    path = tmp_path / "mixed.jsonl"
    path.write_text(
        json.dumps(
            {
                "record_id": "r1",
                "description": "roof",
                "scope_id": "envelope.roofing",
                "annotation_status": "approved",
                "weak_label": {"status": "labeled"},
            }
        )
        + "\n"
    )
    monkeypatch.setattr(sys, "argv", ["scopeatlas", command, str(path)])
    with pytest.raises(SystemExit, match="Weak labels cannot"):
        main()
