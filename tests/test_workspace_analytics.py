import json

from scopeatlas import workspace_analytics as analytics


def test_summary_filters_sources_and_counts_only_observed_records(monkeypatch):
    monkeypatch.setattr(
        analytics,
        "load_taxonomy",
        lambda: {"scopes": [{"id": "roof", "label": "Roof"}]},
    )
    monkeypatch.setattr(
        analytics,
        "classify_rules",
        lambda text, _: {
            "primary_scope": {"scope_id": "roof"},
            "abstained": text == "unclear",
            "confidence_score": 0.6,
        },
    )
    records = [
        {
            "record_id": "1",
            "source_id": "a",
            "municipality_id": "city",
            "description": "roof",
            "latitude": 40,
            "longitude": -75,
        },
        {
            "record_id": "2",
            "source_id": "a",
            "municipality_id": "city",
            "description": "unclear",
        },
        {
            "record_id": "3",
            "source_id": "b",
            "municipality_id": "other",
            "description": "roof",
        },
    ]
    analytics.summarize.cache_clear()
    result = analytics.summarize(json.dumps(records), "a", "test")
    assert result["total"] == result["described"] == result["analyzed"] == 2
    assert result["classified"] == result["unfamiliar"] == 1
    assert result["municipalities"] == [
        {"id": "city", "count": 2, "coordinates": [-75.0, 40.0]}
    ]
    assert result["scopes"] == [{"id": "roof", "label": "Roof", "count": 2}]
    assert sum(item["count"] for item in result["confidence"]) == 2
    analytics.summarize.cache_clear()


def test_missing_review_database_is_empty(tmp_path):
    assert analytics.review_activity(tmp_path / "missing.sqlite3") == []
