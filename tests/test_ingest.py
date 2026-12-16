from __future__ import annotations

import json

import httpx
import pytest
from scopeatlas import ingest as ingest_module
from scopeatlas.ingest import fetch_source_pages, ingest, sources


def source(adapter="socrata", **overrides):
    return {
        "id": "test-source",
        "municipality_id": "test-city",
        "city": "Test City",
        "dataset_id": "permits",
        "portal": "https://data.example.gov",
        "url": "https://data.example.gov/permits",
        "record_granularity": "permit records",
        "adapter": adapter,
        "request_url": "https://data.example.gov/permits.csv",
        "id_field": "permit_id",
        "description_fields": ["scope"],
        "date_field": "issued_at",
        "permit_type_fields": ["permit_type"],
        "work_type_fields": [],
        **overrides,
    }


class Response:
    def __init__(self, payload, status=200, headers=None):
        self.payload = payload
        self.status_code = status
        self.headers = headers or {}
        self.content = json.dumps(payload).encode()
        self.text = self.content.decode()
        self.is_redirect = 300 <= status < 400

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("bad response", request=None, response=None)


class Client:
    def __init__(self, pages, **kwargs):
        self.pages = pages
        self.kwargs = kwargs
        self.requests = []

    def get(self, url, params=None):
        self.requests.append((url, params))
        return self.pages.pop(0)

    def close(self):
        pass


def configured(monkeypatch, item):
    monkeypatch.setattr(ingest_module, "sources", lambda: [item])


def test_socrata_pagination_uses_mapped_fields_and_order(monkeypatch):
    item = source()
    configured(monkeypatch, item)
    client = Client(
        [
            Response(
                [
                    {
                        "permit_id": "a",
                        "scope": "roof repair",
                        "issued_at": "2025-01-01",
                        "permit_type": "building",
                    }
                ]
            ),
            Response([]),
        ]
    )
    monkeypatch.setattr(ingest_module.httpx, "Client", lambda **kwargs: client)
    pages = list(fetch_source_pages(item, page_size=1, rate_limit=0))
    assert len(pages) == 1
    assert pages[0][0][0]["permit_id"] == "a"
    assert client.requests[0][1]["$order"] == "permit_id"
    assert client.requests[0][1]["$select"] == "permit_id,scope,issued_at,permit_type"


def test_arcgis_features_are_flattened_and_paginated(monkeypatch):
    item = source(
        "arcgis",
        query_url="https://data.example.gov/FeatureServer/0/query",
        object_id_field="OBJECTID",
        include_geometry=True,
    )
    configured(monkeypatch, item)
    client = Client(
        [
            Response(
                {
                    "features": [
                        {
                            "attributes": {
                                "permit_id": "a",
                                "scope": "roof repair",
                                "issued_at": "2025-01-01",
                                "permit_type": "building",
                            },
                            "geometry": {
                                "x": -75.1,
                                "y": 40.0,
                                "spatialReference": {"wkid": 4326},
                            },
                        }
                    ],
                    "exceededTransferLimit": True,
                }
            ),
            Response(
                {
                    "features": [
                        {
                            "attributes": {
                                "permit_id": "b",
                                "scope": "window repair",
                                "issued_at": "2025-01-02",
                                "permit_type": "building",
                            }
                        }
                    ],
                    "exceededTransferLimit": False,
                }
            ),
        ]
    )
    monkeypatch.setattr(ingest_module.httpx, "Client", lambda **kwargs: client)
    pages = list(fetch_source_pages(item, page_size=1, rate_limit=0))
    assert [page[0][0]["permit_id"] for page in pages] == ["a", "b"]
    assert pages[0][0][0]["latitude"] == 40.0
    assert client.requests[1][1]["resultOffset"] == 1


def test_json_download_supports_paged_queries_and_row_validation(monkeypatch):
    item = source(
        "json",
        request_url="https://data.example.gov/api/sql",
        records_path="rows",
        pagination_query="SELECT * FROM permits LIMIT {limit} OFFSET {offset}",
        request_params={"format": "json"},
    )
    configured(monkeypatch, item)
    client = Client(
        [
            Response({"rows": [{"permit_id": "a", "scope": "roof repair"}]}),
            Response({"rows": []}),
        ]
    )
    monkeypatch.setattr(ingest_module.httpx, "Client", lambda **kwargs: client)
    pages = list(fetch_source_pages(item, page_size=1, rate_limit=0))
    assert pages[0][0][0]["scope"] == "roof repair"
    assert client.requests[1][1]["q"].endswith("OFFSET 1")


def test_csv_download_and_local_parquet_import(monkeypatch, tmp_path):
    item = source("csv")
    configured(monkeypatch, item)
    csv_response = Response({})
    csv_response.content = (
        b"permit_id,scope,issued_at,permit_type\na,roof repair,2025-01-01,building\n"
    )
    csv_response.text = csv_response.content.decode()
    client = Client([csv_response])
    monkeypatch.setattr(ingest_module.httpx, "Client", lambda **kwargs: client)
    assert (
        next(iter(ingest_module.fetch_source(item, rate_limit=0)))["permit_id"] == "a"
    )

    import polars as pl

    item = source()
    configured(monkeypatch, item)
    parquet = tmp_path / "input.parquet"
    pl.DataFrame(
        [
            {
                "permit_id": "local-1",
                "scope": "roof repair",
                "issued_at": "2025-02-01",
                "permit_type": "building",
            }
        ]
    ).write_parquet(parquet)
    output = tmp_path / "canonical.jsonl"
    assert ingest("test-source", output, input_path=parquet) == 1
    record = json.loads(output.read_text())
    assert record["source_record_id"] == "local-1"
    assert record["processed_description"] == "roof repair"


def test_schema_validation_rejects_missing_mapped_fields(monkeypatch):
    item = source()
    configured(monkeypatch, item)
    client = Client([Response([{"scope": "roof repair"}])])
    monkeypatch.setattr(ingest_module.httpx, "Client", lambda **kwargs: client)
    with pytest.raises(ValueError, match="missing configured fields: permit_id"):
        list(ingest_module.fetch_source(item, rate_limit=0))


def test_checkpoint_resumes_after_committed_page(monkeypatch, tmp_path):
    monkeypatch.setattr(ingest_module.time, "sleep", lambda _: None)
    item = source()
    configured(monkeypatch, item)
    first = Response(
        [
            {
                "permit_id": "a",
                "scope": "roof repair",
                "issued_at": "2025-01-01",
                "permit_type": "building",
            }
        ]
    )
    failing_client = Client([first])
    get_page = failing_client.get

    def fail_after_first_page(url, params=None):
        if params["$offset"] == 1:
            raise httpx.ConnectError("offline")
        return get_page(url, params)

    failing_client.get = fail_after_first_page
    monkeypatch.setattr(ingest_module.httpx, "Client", lambda **kwargs: failing_client)
    output, checkpoint = tmp_path / "records.jsonl", tmp_path / "state.sqlite3"
    with pytest.raises(httpx.ConnectError):
        ingest(
            "test-source", output, page_size=1, rate_limit=0, checkpoint_path=checkpoint
        )

    second_client = Client(
        [
            Response(
                [
                    {
                        "permit_id": "b",
                        "scope": "window repair",
                        "issued_at": "2025-01-02",
                        "permit_type": "building",
                    }
                ]
            ),
            Response([]),
        ]
    )
    monkeypatch.setattr(ingest_module.httpx, "Client", lambda **kwargs: second_client)
    assert (
        ingest(
            "test-source", output, page_size=1, rate_limit=0, checkpoint_path=checkpoint
        )
        == 2
    )
    assert second_client.requests[0][1]["$offset"] == 1
    assert {
        json.loads(line)["source_record_id"] for line in output.read_text().splitlines()
    } == {"a", "b"}


def test_updated_at_watermark_fetches_changed_records_incrementally(
    monkeypatch, tmp_path
):
    item = source(updated_field="updated_at")
    configured(monkeypatch, item)
    output, checkpoint = tmp_path / "records.jsonl", tmp_path / "state.sqlite3"
    first_client = Client(
        [
            Response(
                [
                    {
                        "permit_id": "a",
                        "scope": "roof repair",
                        "issued_at": "2025-01-01",
                        "permit_type": "building",
                        "updated_at": "2025-01-01T00:00:00Z",
                    }
                ]
            ),
            Response([]),
        ]
    )
    monkeypatch.setattr(ingest_module.httpx, "Client", lambda **kwargs: first_client)
    assert (
        ingest(
            "test-source", output, page_size=1, rate_limit=0, checkpoint_path=checkpoint
        )
        == 1
    )

    second_client = Client(
        [
            Response(
                [
                    {
                        "permit_id": "a",
                        "scope": "roof and gutter repair",
                        "issued_at": "2025-01-01",
                        "permit_type": "building",
                        "updated_at": "2025-01-02T00:00:00Z",
                    }
                ]
            ),
            Response([]),
        ]
    )
    monkeypatch.setattr(ingest_module.httpx, "Client", lambda **kwargs: second_client)
    assert (
        ingest(
            "test-source", output, page_size=1, rate_limit=0, checkpoint_path=checkpoint
        )
        == 1
    )
    assert (
        second_client.requests[0][1]["$where"]
        == "(updated_at >= '2025-01-01T00:00:00Z')"
    )
    record = json.loads(output.read_text())
    assert record["processed_description"] == "roof and gutter repair"


def test_source_manifest_configures_six_city_sources_and_additional_catalogs():
    configured_sources = sources()
    ids = {item["id"] for item in configured_sources}
    assert {
        "los-angeles-building-permits",
        "san-francisco-building-permits",
        "new-orleans-permits",
        "nyc-dob-now-approved-permits",
        "philadelphia-building-zoning-permits",
    } <= ids
    assert all(
        item["description_fields"] and item["id_field"] for item in configured_sources
    )
