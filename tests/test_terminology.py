import json
import sys

import pytest
from scopeatlas.cli import main
from scopeatlas.terminology import analyze, load_config


def row(rid, city, description, permit):
    return {
        "record_id": rid,
        "municipality_id": city,
        "original_description": description,
        "source_classifications": {"permit_type": [permit], "work_type": []},
    }


@pytest.fixture
def records():
    return [
        row("a1", "city-a", "New ELEC panel work", "Electrical Permit"),
        row("a2", "city-a", "Replace electrical panel", "Electrical Permit"),
        row("a3", "city-a", "Repair roof", "General Permit"),
        row("b1", "city-b", "Rewire dwelling", "Trade Permit"),
        row("b2", "city-b", "Electrical service replacement", "Trade Permit"),
        row("b3", "city-b", "Roof replacement", "Building Permit"),
    ]


def test_cross_city_distributions_abbreviations_and_evidence(records):
    report = analyze(records, threshold=0.2, min_support=1)
    assert report["cross_city_available"]
    assert report["cities"]["city-a"]["records"] == 3
    assert report["cities"]["city-a"]["abbreviations"][0]["token"] == "ELEC"
    assert report["cities"]["city-a"]["municipal_classifications"][0]["documents"] == 2
    comparison = next(
        s
        for s in report["scope_classification_comparison"]
        if s["scope_id"] == "systems.electrical"
    )
    assert set(comparison["cities"]) == {"city-a", "city-b"}
    candidate = next(
        c
        for c in report["mapping_candidates"]
        if c["municipality_id"] == "city-a"
        and c["source_value"] == "Electrical Permit"
        and c["scope_id"] == "systems.electrical"
    )
    assert candidate["support"] == 2 and candidate["support_rate"] == 1
    assert candidate["evidence"][0]["record_id"] == "a1"
    assert candidate["evidence"][0]["matches"][0]["end_char"] > 0
    assert any(
        p["cross_city"] and "systems.electrical" in p["shared_scopes"]
        for p in report["similar_pairs"]
    )
    assert any(len(c["cities"]) > 1 for c in report["clusters"])
    assert any(i.get("cross_city") for i in report["potential_inconsistencies"])


def test_inconsistent_source_labels_and_negation():
    records = [
        row("1", "city-a", "Replace roof", "General"),
        row("2", "city-a", "Repair roof", "General"),
        row("3", "city-a", "Install plumbing", "General"),
        row("4", "city-a", "No plumbing; replace roof", "General"),
    ]
    report = analyze(records, min_support=1)
    assert not report["cross_city_available"]
    conflict = next(
        i for i in report["potential_inconsistencies"] if "scope_support" in i
    )
    assert conflict["scope_support"]["envelope.roofing"] == 3
    assert conflict["scope_support"]["systems.plumbing"] == 1


def test_reproducibility_and_invalid_inputs(records, tmp_path):
    first = analyze(records, min_support=1)
    second = analyze(list(reversed(records)), min_support=1)
    assert first == second
    with pytest.raises(ValueError, match="unique record_id"):
        analyze(records + [records[0]])
    with pytest.raises(ValueError, match="limits"):
        analyze(records, threshold=1.1)
    bad = tmp_path / "config.json"
    bad.write_text(
        json.dumps(
            {
                "version": "1",
                "taxonomy_version": "bad",
                "aliases": [],
                "abbreviations": {},
            }
        )
    )
    with pytest.raises(ValueError, match="matching taxonomy"):
        load_config(bad)
    empty = analyze([row("empty", "city-a", "", "Unknown")])
    assert empty["missing_descriptions"] == 1
    assert empty["similarity"]["method"] == "unavailable"


def test_cli_report_and_input_protection(records, tmp_path, monkeypatch, capsys):
    source, output = tmp_path / "input.jsonl", tmp_path / "report.json"
    source.write_text("".join(json.dumps(r) + "\n" for r in records))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "scopeatlas",
            "terminology",
            str(source),
            "--output",
            str(output),
            "--min-support",
            "1",
        ],
    )
    main()
    assert json.loads(output.read_text())["records"] == len(records)
    monkeypatch.setattr(
        sys, "argv", ["scopeatlas", "terminology", str(source), "--limit", "2"]
    )
    main()
    assert json.loads(capsys.readouterr().out)["cross_city_available"]
    monkeypatch.setattr(
        sys, "argv", ["scopeatlas", "terminology", str(source), "--output", str(source)]
    )
    with pytest.raises(SystemExit, match="differ"):
        main()
