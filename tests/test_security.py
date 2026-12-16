import csv
import io

import httpx
import pytest
from fastapi.testclient import TestClient
from scopeatlas import api
from scopeatlas.ingest import fetch_source, sources
from scopeatlas.review_store import save_annotation


def test_unconfigured_source_cannot_target_local_services(monkeypatch):
    source = sources()[0] | {"portal": "http://127.0.0.1:8000"}
    called = False

    def client(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("network client must not be constructed")

    monkeypatch.setattr("scopeatlas.ingest.httpx.Client", client)
    with pytest.raises(ValueError, match="configured public data sources"):
        list(fetch_source(source, limit=1))
    assert not called


def test_configured_source_never_follows_redirects(monkeypatch):
    class RedirectClient:
        def __init__(self, **kwargs):
            assert kwargs["follow_redirects"] is False

        def get(self, url, **kwargs):
            return httpx.Response(
                302,
                headers={"Location": "http://127.0.0.1/admin"},
                request=httpx.Request("GET", url),
            )

        def close(self):
            pass

    monkeypatch.setattr("scopeatlas.ingest.httpx.Client", RedirectClient)
    with pytest.raises(ValueError, match="redirects are not followed"):
        list(fetch_source(sources()[0], limit=1))


def test_csv_export_escapes_formula_cells(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOPEATLAS_REVIEWS_DB", str(tmp_path / "reviews.sqlite3"))
    monkeypatch.setenv("SCOPEATLAS_DATA", str(tmp_path / "permits.jsonl"))
    api._records = lambda: [{"record_id": "permit-1"}]
    save_annotation(
        {
            "record_id": "permit-1",
            "reviewer_id": "=1+1",
        "taxonomy_version": api.load_taxonomy()["taxonomy_version"],
            "primary_scope": "@SUM(A1:A2)",
            "secondary_scopes": [],
            "trades": [],
            "evidence_spans": [],
            "reviewer_notes": "  +CMD()",
            "insufficient_information": False,
            "annotation_status": "approved",
        }
    )
    with TestClient(api.app) as client:
        response = client.get("/api/v1/reviews/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert rows[0]["reviewer_id"] == "'=1+1"
    assert rows[0]["primary_scope"] == "'@SUM(A1:A2)"
    assert rows[0]["reviewer_notes"] == "'  +CMD()"


@pytest.mark.parametrize("cell", ["=1+1", "+SUM(A1)", "-2+3", "@SUM(A1)", "\t=1", "\r=1", "\n=1"])
def test_spreadsheet_prefixes_are_neutralized(cell):
    assert api._spreadsheet_cell(cell) == "'" + cell
