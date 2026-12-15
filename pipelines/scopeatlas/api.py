from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import polars as pl
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator

from .core import ROOT, classify_rules, load_taxonomy
from .review_store import approved_export, history, recent, save_annotation

app = FastAPI(
    title="ScopeAtlas API",
    version="0.1.0",
    description="Construction scope research API. Rule outputs are weak labels, not verified classifications.",
)
origins = os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
    allow_credentials=False,
)


class ClassificationRequest(BaseModel):
    description: str = Field(min_length=1, max_length=12000)


class AnnotationRequest(BaseModel):
    record_id: str = Field(min_length=1, max_length=200)
    reviewer_id: str = Field(min_length=1, max_length=120)
    primary_scope: str | None = Field(default=None, max_length=120)
    secondary_scopes: list[str] = Field(default_factory=list, max_length=20)
    trades: list[str] = Field(default_factory=list, max_length=20)
    evidence_spans: list[dict[str, Any]] = Field(default_factory=list, max_length=40)
    reviewer_notes: str = Field(default="", max_length=4000)
    insufficient_information: bool = False
    annotation_status: str = Field(default="approved", pattern="^(draft|approved)$")

    @model_validator(mode="after")
    def require_scope_unless_insufficient(self):
        if not self.insufficient_information and not self.primary_scope:
            raise ValueError("Choose a primary scope or mark the record insufficient")
        return self


def _dataset_files() -> list[Path]:
    path = Path(os.getenv("SCOPEATLAS_DATA", ROOT / "datasets/processed"))
    if path.is_file():
        return [path] if path.suffix in {".jsonl", ".parquet"} else []
    return (
        sorted([*path.glob("*.jsonl"), *path.glob("*.parquet")])
        if path.is_dir()
        else []
    )


def _records() -> list[dict[str, Any]]:
    found = []
    for file in _dataset_files():
        try:
            if file.suffix == ".parquet":
                found.extend(pl.read_parquet(file).to_dicts())
            else:
                with file.open() as f:
                    for line in f:
                        if line.strip():
                            found.append(json.loads(line))
        except (OSError, json.JSONDecodeError, pl.exceptions.PolarsError):
            continue
    return found


def _public_permit(record: dict[str, Any]) -> dict[str, Any]:
    return {
        key: record.get(key)
        for key in (
            "record_id",
            "municipality_id",
            "source_id",
            "source_url",
            "record_granularity",
            "processed_description",
            "issued_date",
            "source_permit_type",
            "source_work_type",
        )
    }


@app.get("/health")
def health():
    return {"status": "ok", "service": "scopeatlas-api"}


@app.get("/api/v1/taxonomy")
def taxonomy():
    return load_taxonomy()


@app.post("/api/v1/classify")
def classify(request: ClassificationRequest):
    return classify_rules(request.description)


@app.get("/api/v1/overview")
def overview():
    records = _records()
    cities = {r.get("municipality_id") for r in records if r.get("municipality_id")}
    described = sum(bool(r.get("original_description")) for r in records)
    return {
        "record_count": len(records),
        "municipality_count": len(cities),
        "description_coverage": round(described / len(records), 4) if records else None,
        "data_status": "observed records" if records else "no records ingested",
        "taxonomy_version": load_taxonomy()["taxonomy_version"],
        "model_status": "no human-reviewed model registered",
    }


@app.get("/api/v1/permits")
def permits(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    municipality_id: str | None = None,
    query: str = Query(default="", max_length=300),
):
    records = _records()
    needle = query.casefold().strip()
    matching = [
        _public_permit(row)
        for row in records
        if (municipality_id is None or row.get("municipality_id") == municipality_id)
        and (
            not needle
            or needle in str(row.get("processed_description") or "").casefold()
        )
    ]
    return {
        "items": matching[offset : offset + limit],
        "offset": offset,
        "limit": limit,
        "total": len(matching),
    }


@app.get("/api/v1/reviews")
def reviews(limit: int = Query(default=20, ge=1, le=100)):
    return {"items": recent(limit)}


@app.get("/api/v1/permits/{record_id}/reviews")
def permit_reviews(record_id: str):
    return {"items": history(record_id)}


@app.post("/api/v1/reviews")
def create_review(request: AnnotationRequest):
    taxonomy = load_taxonomy()
    scope_ids = {
        item["id"] for item in taxonomy["scopes"] if item.get("status", "active") == "active"
    }
    trade_ids = set(taxonomy["trades"])
    if request.primary_scope is not None and request.primary_scope not in scope_ids:
        raise HTTPException(status_code=422, detail="Unknown primary taxonomy scope")
    if any(scope not in scope_ids for scope in request.secondary_scopes):
        raise HTTPException(status_code=422, detail="Unknown secondary taxonomy scope")
    if any(trade not in trade_ids for trade in request.trades):
        raise HTTPException(status_code=422, detail="Unknown trade label")
    if request.record_id not in {r.get("record_id") for r in _records()}:
        raise HTTPException(
            status_code=404, detail="Permit record not found in the ingested dataset"
        )
    if request.insufficient_information:
        request.primary_scope = None
        request.secondary_scopes = []
    return save_annotation(
        {**request.model_dump(), "taxonomy_version": taxonomy["taxonomy_version"]}
    )


@app.get("/api/v1/reviews/export")
def export_reviews():
    return {
        "annotation_status": "approved human annotations only",
        "items": approved_export(),
    }
