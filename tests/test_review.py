import json

from fastapi.testclient import TestClient
from scopeatlas.api import app


def test_review_flow_writes_immutable_history_and_exports_approved_only(
    tmp_path, monkeypatch
):
    source = tmp_path / "records.jsonl"
    source.write_text(
        json.dumps(
            {
                "record_id": "record-1",
                "municipality_id": "austin-tx",
                "source_id": "austin-construction-permits",
                "source_url": "https://example.invalid/source",
                "record_granularity": "permit",
                "processed_description": "replace existing roof",
                "original_description": "Replace existing roof",
                "issued_date": "2026-01-01",
                "source_permit_type": "Building",
                "source_work_type": "Repair",
            }
        )
        + "\n"
    )
    monkeypatch.setenv("SCOPEATLAS_DATA", str(source))
    monkeypatch.setenv("SCOPEATLAS_REVIEWS_DB", str(tmp_path / "reviews.sqlite3"))
    client = TestClient(app)

    permit = client.get("/api/v1/permits").json()["items"][0]
    assert permit["processed_description"] == "replace existing roof"
    assert "original_description" not in permit

    draft = {
        "record_id": "record-1",
        "reviewer_id": "reviewer-a",
        "primary_scope": "envelope.roofing",
        "annotation_status": "draft",
        "reviewer_notes": "Roof covering replacement.",
    }
    assert client.post("/api/v1/reviews", json=draft).status_code == 200
    approved = {**draft, "annotation_status": "approved"}
    assert client.post("/api/v1/reviews", json=approved).status_code == 200

    history = client.get("/api/v1/permits/record-1/reviews").json()["items"]
    assert len(history) == 2
    assert {item["annotation_status"] for item in history} == {"draft", "approved"}
    assert len(client.get("/api/v1/reviews/export").json()["items"]) == 1

    import sys

    from scopeatlas.cli import main

    export_path = tmp_path / "approved.jsonl"
    monkeypatch.setattr(
        sys, "argv", ["scopeatlas", "export-reviewed", "--output", str(export_path)]
    )
    main()
    exported = json.loads(export_path.read_text())
    assert exported["description"] == "replace existing roof"
    assert exported["scope_id"] == "envelope.roofing"
    assert exported["municipality_id"] == "austin-tx"


def test_review_validates_taxonomy_and_record_membership(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOPEATLAS_DATA", str(tmp_path / "empty"))
    monkeypatch.setenv("SCOPEATLAS_REVIEWS_DB", str(tmp_path / "reviews.sqlite3"))
    client = TestClient(app)
    invalid = {
        "record_id": "missing",
        "reviewer_id": "reviewer-a",
        "primary_scope": "made.up",
    }
    assert client.post("/api/v1/reviews", json=invalid).status_code == 422
    invalid["primary_scope"] = "other.unknown"
    assert client.post("/api/v1/reviews", json=invalid).status_code == 404
