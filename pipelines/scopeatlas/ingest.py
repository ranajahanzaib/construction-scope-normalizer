from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .core import SOURCES_PATH, canonicalize


def sources() -> list[dict]:
    return json.loads(SOURCES_PATH.read_text())["sources"]


def fetch_source(
    source: dict, limit: int | None = None, page_size: int = 500
) -> Iterator[dict]:
    configured = next(
        (
            item
            for item in sources()
            if item["id"] == source.get("id")
            and item["portal"] == source.get("portal")
            and item["dataset_id"] == source.get("dataset_id")
        ),
        None,
    )
    if configured is None:
        raise ValueError("Only configured public data sources can be fetched")
    portal = urlsplit(configured["portal"])
    if (
        portal.scheme != "https"
        or not portal.hostname
        or portal.username
        or portal.password
        or portal.port is not None
    ):
        raise ValueError("Configured source portal must be a plain HTTPS origin")
    source = configured
    base = f"{configured['portal']}/resource/{configured['dataset_id']}.json"
    select = list(
        dict.fromkeys(
            [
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
        )
    )
    select = [x for x in select if x]
    offset = 0
    client = httpx.Client(
        timeout=45,
        follow_redirects=False,
        headers={"User-Agent": "ScopeAtlas research ingestion/0.1 (public open data)"},
    )
    try:
        while limit is None or offset < limit:
            params = {
                "$select": ",".join(select),
                "$limit": min(page_size, limit - offset) if limit else page_size,
                "$offset": offset,
                "$order": source["id_field"],
            }
            response = None
            for attempt in range(5):
                try:
                    response = client.get(base, params=params)
                    if response.is_redirect:
                        raise ValueError("Source redirects are not followed")
                    if response.status_code in (429, 500, 502, 503, 504):
                        time.sleep(min(2**attempt, 15))
                        continue
                    if response.is_error:
                        response.raise_for_status()
                    break
                except httpx.TransportError:
                    if attempt == 4:
                        raise
                    time.sleep(min(2**attempt, 15))
            rows = response.json()
            if not rows:
                break
            yield from rows
            offset += len(rows)
            if len(rows) < params["$limit"]:
                break
            time.sleep(0.15)
    finally:
        client.close()


def ingest(source_id: str, output: Path, limit: int | None = None) -> int:
    source = next((s for s in sources() if s["id"] == source_id), None)
    if not source:
        raise ValueError(f"unknown source {source_id!r}; use --list-sources")
    output.parent.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    records = []
    for raw in fetch_source(source, limit=limit):
        row = canonicalize(raw, source)
        if row["record_id"] in seen:
            continue
        seen.add(row["record_id"])
        records.append(row)
    if output.suffix == ".parquet":
        import polars as pl

        pl.DataFrame(records).write_parquet(output)
    else:
        with output.open("w") as f:
            for row in records:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return len(records)
