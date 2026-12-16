from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .core import SOURCES_PATH, canonicalize


def sources() -> list[dict]:
    return json.loads(SOURCES_PATH.read_text())["sources"]


def _configured_source(source: dict) -> dict:
    configured = next(
        (
            item
            for item in sources()
            if item["id"] == source.get("id")
            and item.get("dataset_id") == source.get("dataset_id")
            and item["portal"] == source.get("portal")
        ),
        None,
    )
    if configured is None:
        raise ValueError("Only configured public data sources can be fetched")
    return configured


def _validate_source(source: dict) -> tuple[str, str]:
    adapter = source.get("adapter", "socrata")
    if adapter not in {"socrata", "arcgis", "csv", "json"}:
        raise ValueError(f"Unsupported source adapter: {adapter}")
    request_url = source.get("request_url")
    if adapter == "socrata":
        request_url = f"{source['portal']}/resource/{source['dataset_id']}.json"
    if adapter == "arcgis":
        request_url = source.get("query_url")
    if not request_url:
        raise ValueError(f"Source {source['id']} has no request URL")
    parsed = urlsplit(request_url)
    portal = urlsplit(source["portal"])
    if (
        portal.scheme != "https"
        or not portal.hostname
        or portal.username
        or portal.password
        or portal.port is not None
        or
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.port is not None
        or parsed.hostname.lower() != (portal.hostname or "").lower()
        or parsed.fragment
    ):
        raise ValueError("Source request URL must use its configured HTTPS portal")
    if not source.get("id_field") or not source.get("description_fields"):
        raise ValueError("Source must configure an ID field and description fields")
    return adapter, request_url


def _selected_fields(source: dict) -> list[str]:
    fields = [
        source["id_field"],
        *source["description_fields"],
        source.get("date_field", ""),
        *source.get("permit_type_fields", source.get("type_fields", [])),
        *source.get("work_type_fields", []),
        source.get("latitude_field", ""),
        source.get("longitude_field", ""),
        source.get("updated_field", ""),
        source.get("project_group_field", ""),
        source.get("global_project_group_field", ""),
    ]
    return list(dict.fromkeys(field for field in fields if field))


def _records_from_json(payload: object, source: dict) -> list[dict]:
    if isinstance(payload, list):
        records = payload
    elif isinstance(payload, dict):
        path = source.get("records_path")
        records = payload
        if path:
            for key in path.split("."):
                if not isinstance(records, dict) or key not in records:
                    raise ValueError(
                        f"JSON response does not contain records_path {path!r}"
                    )
                records = records[key]
        elif isinstance(payload.get("features"), list):
            records = payload["features"]
        elif isinstance(payload.get("rows"), list):
            records = payload["rows"]
        elif isinstance(payload.get("results"), list):
            records = payload["results"]
    else:
        raise TypeError("Source response must be a JSON object or array")
    if not isinstance(records, list) or any(
        not isinstance(row, dict) for row in records
    ):
        raise ValueError("Source response rows must be JSON objects")
    flattened = []
    for record in records:
        row = record.get("attributes", record.get("properties", record))
        if not isinstance(row, dict):
            raise TypeError("Source response row attributes must be a JSON object")
        row = dict(row)
        geometry = record.get("geometry")
        spatial_reference = (
            geometry.get("spatialReference") if isinstance(geometry, dict) else None
        )
        if isinstance(spatial_reference, dict) and spatial_reference.get("wkid") == 4326:
            row.setdefault("longitude", geometry.get("x"))
            row.setdefault("latitude", geometry.get("y"))
        flattened.append(row)
    return flattened


def _validate_rows(rows: list[dict], source: dict) -> list[dict]:
    required = {source["id_field"], *source["description_fields"]}
    for index, row in enumerate(rows):
        missing = required.difference(row)
        if missing:
            raise ValueError(
                f"Source {source['id']} row {index} is missing configured fields: "
                f"{', '.join(sorted(missing))}"
            )
        if row[source["id_field"]] in (None, ""):
            raise ValueError(
                f"Source {source['id']} row {index} has an empty record ID"
            )
    return rows


def _get_page(
    client: httpx.Client,
    source: dict,
    adapter: str,
    request_url: str,
    offset: int,
    page_size: int,
    since: str | None = None,
) -> tuple[list[dict], bool]:
    fields = _selected_fields(source)
    if adapter == "socrata":
        params = {
            "$select": ",".join(fields),
            "$limit": page_size,
            "$offset": offset,
            "$order": (
                f"{source['updated_field']} ASC, {source['id_field']} ASC"
                if source.get("updated_field")
                else source["id_field"]
            ),
        }
        where = [source["where"]] if source.get("where") else []
        if since and source.get("updated_field"):
            where.append(f"{source['updated_field']} >= '{since}'")
        if where:
            params["$where"] = " AND ".join(f"({term})" for term in where)
    elif adapter == "arcgis":
        params = {
            "f": "json",
            "where": source.get("where", "1=1"),
            "outFields": ",".join(fields),
            "returnGeometry": "true" if source.get("include_geometry") else "false",
            "resultOffset": offset,
            "resultRecordCount": page_size,
            "orderByFields": source.get("object_id_field", source["id_field"]),
        }
    elif adapter in {"csv", "json"}:
        if offset and not source.get("pagination_query"):
            return [], False
        params = dict(source.get("request_params", {}))
        if source.get("pagination_query"):
            params[source.get("pagination_param", "q")] = source[
                "pagination_query"
            ].format(limit=page_size, offset=offset)
    else:
        raise ValueError(f"Unsupported source adapter: {adapter}")

    response = None
    for attempt in range(5):
        try:
            response = client.get(request_url, params=params)
            if response.is_redirect:
                raise ValueError("Source redirects are not followed")
            if response.status_code in (429, 500, 502, 503, 504):
                if attempt == 4:
                    response.raise_for_status()
                time.sleep(min(2**attempt, 15))
                continue
            response.raise_for_status()
            break
        except httpx.TransportError:
            if attempt == 4:
                raise
            time.sleep(min(2**attempt, 15))
    if response is None:
        return [], False

    if adapter == "csv":
        if len(response.content) > source.get("max_response_bytes", 50_000_000):
            raise ValueError("CSV source response exceeds its configured size limit")
        rows = list(csv.DictReader(io.StringIO(response.text)))
        return _validate_rows(rows, source), False
    if len(response.content) > source.get("max_response_bytes", 50_000_000):
        raise ValueError("JSON source response exceeds its configured size limit")
    try:
        payload = response.json()
    except ValueError as exc:
        raise ValueError(f"Source {source['id']} did not return valid JSON") from exc
    if adapter == "arcgis" and isinstance(payload, dict) and payload.get("error"):
        raise ValueError(
            f"ArcGIS source error: {payload['error'].get('message', 'unknown error')}"
        )
    rows = _validate_rows(_records_from_json(payload, source), source)
    if adapter == "arcgis":
        return rows, bool(payload.get("exceededTransferLimit"))
    if adapter == "socrata":
        return rows, len(rows) == page_size
    if source.get("pagination_query"):
        return rows, len(rows) == page_size
    return rows, False


def fetch_source_pages(
    source: dict,
    limit: int | None = None,
    page_size: int = 500,
    *,
    offset: int = 0,
    since: str | None = None,
    rate_limit: float = 0.15,
) -> Iterator[tuple[list[dict], int, bool]]:
    configured = _configured_source(source)
    adapter, request_url = _validate_source(configured)
    if page_size < 1 or rate_limit < 0:
        raise ValueError("Page size must be positive and rate limit cannot be negative")
    if limit is not None and limit < 1:
        raise ValueError("Limit must be positive")
    client = httpx.Client(
        timeout=60,
        follow_redirects=False,
        headers={"User-Agent": "ScopeAtlas research ingestion/0.1 (public open data)"},
    )
    current = offset
    fetched = offset
    try:
        while limit is None or fetched < limit:
            size = min(page_size, limit - fetched) if limit else page_size
            rows, has_more = _get_page(
                client, configured, adapter, request_url, current, size, since
            )
            if not rows:
                break
            rows = rows[:size]
            next_offset = current + len(rows)
            fetched += len(rows)
            yield rows, next_offset, has_more and (limit is None or fetched < limit)
            if not has_more or (limit is not None and fetched >= limit):
                break
            current = next_offset
            if rate_limit:
                time.sleep(rate_limit)
    finally:
        client.close()


def fetch_source(
    source: dict,
    limit: int | None = None,
    page_size: int = 500,
    *,
    rate_limit: float = 0.15,
) -> Iterator[dict]:
    for rows, _, _ in fetch_source_pages(
        source, limit, page_size, rate_limit=rate_limit
    ):
        yield from rows


def _read_local(path: Path) -> list[dict]:
    if not path.is_file():
        raise ValueError(f"Local import file does not exist: {path}")
    if path.suffix == ".parquet":
        import polars as pl

        return pl.read_parquet(path).to_dicts()
    if path.suffix == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as stream:
            return list(csv.DictReader(stream))
    if path.suffix in {".json", ".geojson"}:
        return _records_from_json(
            json.loads(path.read_text()), {"id_field": "", "description_fields": []}
        )
    if path.suffix == ".jsonl":
        return [
            json.loads(line) for line in path.read_text().splitlines() if line.strip()
        ]
    raise ValueError(
        "Local import supports .csv, .json, .geojson, .jsonl, and .parquet files"
    )


def _checkpoint_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE IF NOT EXISTS checkpoint (source_id TEXT PRIMARY KEY, "
        "manifest_hash TEXT NOT NULL, next_offset INTEGER NOT NULL DEFAULT 0, "
        "completed INTEGER NOT NULL DEFAULT 0, watermark TEXT)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS staged_records (source_id TEXT NOT NULL, "
        "record_id TEXT NOT NULL, row_json TEXT NOT NULL, PRIMARY KEY(source_id, record_id))"
    )
    return db


def _write_output(output: Path, records: list[dict]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.suffix == ".parquet":
        import polars as pl

        pl.DataFrame(records).write_parquet(output)
    else:
        with output.open("w", encoding="utf-8") as stream:
            for row in records:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def ingest(
    source_id: str,
    output: Path,
    limit: int | None = None,
    *,
    input_path: Path | None = None,
    checkpoint_path: Path | None = None,
    page_size: int = 500,
    rate_limit: float = 0.15,
) -> int:
    source = next((item for item in sources() if item["id"] == source_id), None)
    if source is None:
        raise ValueError(f"unknown source {source_id!r}; use --list-sources")
    if input_path is not None:
        raw_rows = _validate_rows(_read_local(input_path), source)
        records = [canonicalize(row, source) for row in raw_rows[:limit]]
        _write_output(output, records)
        return len(records)

    checkpoint_path = checkpoint_path or output.with_suffix(
        output.suffix + ".checkpoint.sqlite3"
    )
    signature = hashlib.sha256(json.dumps(source, sort_keys=True).encode()).hexdigest()
    db = _checkpoint_db(checkpoint_path)
    try:
        existing = db.execute(
            "SELECT manifest_hash, next_offset, completed, watermark FROM checkpoint WHERE source_id = ?",
            (source_id,),
        ).fetchone()
        if existing and existing[0] != signature:
            db.execute("DELETE FROM checkpoint WHERE source_id = ?", (source_id,))
            db.execute("DELETE FROM staged_records WHERE source_id = ?", (source_id,))
            db.commit()
            existing = None
        offset = existing[1] if existing and not existing[2] else 0
        since = (
            existing[3]
            if existing and existing[2] and source.get("updated_field")
            else None
        )
        if not existing:
            db.execute(
                "INSERT INTO checkpoint(source_id, manifest_hash, next_offset, completed) "
                "VALUES(?, ?, 0, 0)",
                (source_id, signature),
            )
            db.commit()
        elif existing[2]:
            db.execute(
                "UPDATE checkpoint SET next_offset=0, completed=0 WHERE source_id=?",
                (source_id,),
            )
            db.commit()

        for raw_page, next_offset, has_more in fetch_source_pages(
            source,
            limit=limit,
            page_size=page_size,
            offset=offset,
            since=since,
            rate_limit=rate_limit,
        ):
            canonical = [canonicalize(row, source) for row in raw_page]
            page_watermark = max(
                (
                    str(row.get(source.get("updated_field", "")) or "")
                    for row in raw_page
                ),
                default="",
            )
            with db:
                db.executemany(
                    "INSERT INTO staged_records(source_id, record_id, row_json) VALUES(?, ?, ?) "
                    "ON CONFLICT(source_id, record_id) DO UPDATE SET row_json=excluded.row_json",
                    [
                        (
                            source_id,
                            row["record_id"],
                            json.dumps(row, ensure_ascii=False),
                        )
                        for row in canonical
                    ],
                )
                db.execute(
                    "UPDATE checkpoint SET next_offset=?, completed=?, watermark="
                    "CASE WHEN ? > COALESCE(watermark, '') THEN ? ELSE watermark END "
                    "WHERE source_id=?",
                    (
                        next_offset,
                        int(not has_more),
                        page_watermark,
                        page_watermark,
                        source_id,
                    ),
                )
        with db:
            db.execute(
                "UPDATE checkpoint SET completed=1 WHERE source_id=?",
                (source_id,),
            )
        staged = db.execute(
            "SELECT row_json FROM staged_records WHERE source_id=? ORDER BY record_id",
            (source_id,),
        ).fetchall()
        records = [json.loads(row[0]) for row in staged]
        _write_output(output, records)
        return len(records)
    finally:
        db.close()
