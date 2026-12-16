import json

import pytest
from scopeatlas.core import canonicalize
from scopeatlas.split_evaluation import evaluate_manifest
from scopeatlas.splits import build_manifest, leakage_groups, write_immutable


def row(rid, city, description, **extra):
    return {
        "record_id": rid,
        "municipality_id": city,
        "description": description,
        "annotation_status": "approved",
        "scope_id": "roof" if "roof" in description else "other",
        **extra,
    }


def sample():
    return [
        row(
            f"{city}-{i}",
            city,
            f"{'roof' if i % 2 else 'electrical'} item{i} {city}",
            issued_date=f"202{int(city == 'b') + 1}-01-01",
            semantic_embedding=[float(i % 2), float(i % 3)],
            source_permit_type=f"type{i % 2}",
        )
        for city in ("a", "b", "c")
        for i in range(12)
    ]


def assert_separated(manifest):
    groups = manifest["leakage_groups"]
    for fold in manifest["folds"]:
        if fold.get("unavailable"):
            continue
        train = {groups[i] for i in fold["train_record_ids"]}
        test = {groups[i] for i in fold["test_record_ids"]}
        assert not train & test


def test_leakage_groups_include_near_templates_projects_and_transitive_links():
    records = [
        row("a", "city", "one two three four five six seven"),
        row(
            "b", "city", "one two three four five six seven eight", project_group_id="p"
        ),
        row("c", "city", "unrelated project", project_group_id="p"),
        row("d", "city", "install new roof on building 12"),
        row("e", "city", "install new roof on building 34"),
        row("f", "other", "separate work", global_project_group_id="global"),
        row("g", "city", "different work", global_project_group_id="global"),
        row("h", "other", "unique", project_group_id="p"),
    ]
    groups = leakage_groups(records)
    assert groups["a"] == groups["b"] == groups["c"]
    assert groups["d"] == groups["e"]
    assert groups["f"] == groups["g"]
    assert groups["h"] != groups["c"]
    assert leakage_groups(records[::-1]) == groups


def test_duplicate_ids_rejected():
    with pytest.raises(ValueError, match="unique"):
        leakage_groups([row("a", "x", "one"), row("a", "y", "two")])


def test_city_and_grouped_random_are_reproducible_and_separated():
    records = sample() + [row("copy", "b", "roof item1 a")]
    for method in ("city", "grouped-random"):
        manifest = build_manifest(records, method)
        assert manifest == build_manifest(records[::-1], method)
        assert_separated(manifest)
    city = build_manifest(records, "city")["folds"][0]
    assert "copy" in city["excluded_overlap_record_ids"]
    random = build_manifest(records, "random")
    assert random["comparison"] == "optimistic record-level baseline"
    assert random == build_manifest(records[::-1], "random")


def test_temporal_purges_cross_boundary_groups():
    records = [
        row("old", "a", "shared roof", issued_date="2020-01-01"),
        row("new", "a", "shared roof", issued_date="2022-01-01"),
        row("train", "a", "electrical work", issued_date="2021-12-31"),
        row(
            "revision",
            "a",
            "historic plumbing",
            issued_date="2020-01-01",
            source_updated_at="2023-01-01",
        ),
    ]
    manifest = build_manifest(records, "temporal", cutoff="2022-01-01")
    assert manifest["folds"][0] == {
        "train_record_ids": ["train"],
        "test_record_ids": ["new"],
        "excluded_overlap_record_ids": ["old"],
        "excluded_future_revision_record_ids": ["revision"],
        "unverified_revision_date_record_ids": ["train"],
        "overlapping_group_count": 0,
    }
    assert_separated(manifest)
    with pytest.raises(ValueError, match="cutoff"):
        build_manifest(records, "temporal")
    with pytest.raises(ValueError):
        build_manifest([row("bad", "a", "work")], "temporal", cutoff="2022-01-01")


def test_adaptation_freezes_test_and_repeats_exact_budgets():
    records = sample()
    manifest = build_manifest(
        records, "adaptation", seeds=[3, 4], budgets=[0, 2, 4, 99]
    )
    assert_separated(manifest)
    for city in ("a", "b", "c"):
        folds = [f for f in manifest["folds"] if f["held_out_municipality"] == city]
        assert len({tuple(f["test_record_ids"]) for f in folds}) == 1
        for fold in folds:
            if fold["adaptation_budget"] == 99:
                assert "unavailable" in fold
            else:
                assert len(fold["adaptation_record_ids"]) == fold["adaptation_budget"]
    assert manifest == build_manifest(
        records[::-1], "adaptation", seeds=[3, 4], budgets=[0, 2, 4, 99]
    )


def test_manifest_is_immutable(tmp_path):
    path = tmp_path / "split.json"
    manifest = build_manifest(sample(), "city")
    write_immutable(path, manifest)
    write_immutable(path, manifest)
    with pytest.raises(ValueError, match="overwrite"):
        write_immutable(path, build_manifest(sample(), "city", seed=2))
    assert json.loads(path.read_text()) == manifest


def test_evaluation_runs_ablation_and_reports_curves():
    records = sample()
    manifest = build_manifest(records, "adaptation", seeds=[1, 2], budgets=[0, 2])
    result = evaluate_manifest(records, manifest, embedding_model="frozen-test-encoder")
    assert len(result["learning_curves"]) == 3 * 2 * 5
    assert all(f["status"] == "evaluated" for f in result["folds"])
    assert all(c["runs"] == 2 for c in result["learning_curves"])


def test_evaluation_rejects_changed_data_and_tampered_splits():
    records = sample()
    manifest = build_manifest(records, "city")
    with pytest.raises(ValueError, match="dataset"):
        evaluate_manifest(records[:-1], manifest)
    manifest["folds"][0]["train_record_ids"].append(
        manifest["folds"][0]["test_record_ids"][0]
    )
    with pytest.raises(ValueError, match="reproducible"):
        evaluate_manifest(records, manifest)


def test_evaluation_requires_approved_labels_and_reports_missing_embeddings():
    records = sample()
    records[0]["annotation_status"] = "weak"
    with pytest.raises(ValueError, match="approved"):
        evaluate_manifest(records, build_manifest(records))
    records[0]["annotation_status"] = "approved"
    for r in records:
        r.pop("semantic_embedding")
    report = evaluate_manifest(
        records, build_manifest(records), ["semantic"], "frozen-test"
    )
    assert all(f["status"] == "unavailable" for f in report["folds"])


def test_text_features_are_fitted_on_training_rows_only(monkeypatch):
    from scopeatlas import split_evaluation

    records = sample()
    manifest = build_manifest(records, "city")
    fitted = []
    original = split_evaluation.TfidfVectorizer

    class RecordingVectorizer(original):
        def fit_transform(self, documents, y=None):
            fitted.append(list(documents))
            return super().fit_transform(documents, y)

    monkeypatch.setattr(split_evaluation, "TfidfVectorizer", RecordingVectorizer)
    evaluate_manifest(records, manifest, ["description"])
    by_id = {r["record_id"]: r["description"] for r in records}
    assert fitted == [
        [by_id[i] for i in fold["train_record_ids"]] for fold in manifest["folds"]
    ]


def test_classifier_fit_receives_only_training_partition_labels(monkeypatch):
    from scopeatlas import split_evaluation

    records = sample()
    manifest = build_manifest(records, "city")
    fitted_labels = []
    original = split_evaluation.LogisticRegression

    class RecordingClassifier(original):
        def fit(self, features, labels):
            fitted_labels.append(list(labels))
            return super().fit(features, labels)

    monkeypatch.setattr(split_evaluation, "LogisticRegression", RecordingClassifier)
    evaluate_manifest(records, manifest, ["description"])
    by_id = {record["record_id"]: record for record in records}
    expected = [
        [by_id[record_id]["scope_id"] for record_id in fold["train_record_ids"]]
        for fold in manifest["folds"]
        if not fold.get("unavailable")
    ]
    assert fitted_labels == expected


def test_canonicalize_preserves_configured_project_links():
    source = {
        "id": "s",
        "id_field": "id",
        "description_fields": ["desc"],
        "municipality_id": "city",
        "url": "https://example.org",
        "record_granularity": "permit",
        "project_group_field": "project",
    }
    result = canonicalize({"id": "1", "desc": "roof", "project": "p1"}, source)
    assert result["project_group_id"] == "p1"
