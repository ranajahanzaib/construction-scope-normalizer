from __future__ import annotations

import csv
import io
import json
import os
import secrets
import sqlite3
from pathlib import Path
from typing import Any

import polars as pl
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, model_validator

from . import review_workflow as workflow
from . import workspace_analytics
from .core import ROOT, classify_rules, load_taxonomy
from .preprocessing import normalize_text
from .review_store import history, legacy_export, managed_ids, recent, save_annotation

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
    allow_headers=["Content-Type", "Authorization"],
    allow_credentials=False,
)


class ClassificationRequest(BaseModel):
    description: str = Field(min_length=1, max_length=12000)
    model_id: str = Field(default="rules", max_length=200)


class AnnotationRequest(BaseModel):
    record_id: str = Field(min_length=1, max_length=200)
    reviewer_id: str = Field(min_length=1, max_length=120)
    primary_scope: str | None = Field(default=None, max_length=120)
    secondary_scopes: list[str] = Field(default_factory=list, max_length=20)
    trades: list[str] = Field(default_factory=list, max_length=20)
    construction_lifecycle: str | None = Field(default=None, max_length=120)
    building_use: str | None = Field(default=None, max_length=120)
    evidence_spans: list[dict[str, Any]] = Field(default_factory=list, max_length=40)
    reviewer_notes: str = Field(default="", max_length=4000)
    insufficient_information: bool = False
    annotation_status: str = Field(default="approved", pattern="^(draft|approved)$")

    @model_validator(mode="after")
    def require_scope_unless_insufficient(self):
        if not self.insufficient_information and not self.primary_scope:
            raise ValueError("Choose a primary scope or mark the record insufficient")
        return self


class ReviewTaskRequest(BaseModel):
    record_id: str = Field(min_length=1, max_length=200)
    reviewers: list[str] = Field(min_length=2, max_length=2)
    adjudicator: str = Field(min_length=1, max_length=120)
    confidence: float | None = Field(default=None, ge=0, le=1)
    novelty: float | None = Field(default=None, ge=0, le=1)
    disagreement: float | None = Field(default=None, ge=0, le=1)
    conflict: bool | None = None
    category: str | None = Field(default=None, max_length=120)


class ReviewerAction(BaseModel):
    reviewer_id: str = Field(min_length=1, max_length=120)


class ReassignmentRequest(BaseModel):
    previous_reviewer: str = Field(min_length=1, max_length=120)
    new_reviewer: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=4000)


class AdjudicationRequest(AnnotationRequest):
    reason: str = Field(min_length=1, max_length=4000)


class ReviewExportRequest(BaseModel):
    version: str = Field(min_length=1, max_length=80)
    gold: bool = False


def _workflow(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except workflow.WorkflowError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


def _bearer(authorization):
    if (
        not authorization
        or not authorization.startswith("Bearer ")
        or not authorization[7:]
    ):
        raise HTTPException(status_code=401, detail="Bearer credential required")
    return authorization[7:]


def _reviewer(authorization: str | None = Header(default=None)):
    reviewer = workflow.authenticate(_bearer(authorization))
    if reviewer is None:
        raise HTTPException(status_code=401, detail="Invalid reviewer credential")
    return reviewer


def _admin(authorization: str | None = Header(default=None)):
    expected = os.getenv("SCOPEATLAS_REVIEW_ADMIN_TOKEN", "")
    if len(expected) < 32:
        raise HTTPException(
            status_code=503, detail="Review administration is not configured"
        )
    if not secrets.compare_digest(_bearer(authorization).encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Invalid administration credential")


def _same_reviewer(requested, authenticated):
    if requested != authenticated:
        raise HTTPException(
            status_code=403, detail="Reviewer identity does not match credential"
        )


def _permit(record_id):
    record = next((r for r in _records() if r.get("record_id") == record_id), None)
    if record is None:
        raise HTTPException(
            status_code=404, detail="Permit record not found in the ingested dataset"
        )
    return record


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
    if request.model_id == "rules":
        return classify_rules(request.description)
    from .model_registry import Registry, default_path

    if not default_path().is_file():
        raise HTTPException(status_code=404, detail="No active model is registered")
    try:
        active = Registry().active()
        if not active or active["manifest"]["model_id"] != request.model_id:
            raise ValueError("Requested model is not active")
        return workspace_analytics.predict_registered(active, request.description)
    except (ValueError, OSError, ImportError, sqlite3.Error) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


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


@app.get("/api/v1/workspace")
def workspace(source_id: str | None = Query(default=None, max_length=160)):
    from .model_registry import Registry, default_path
    from .review_store import db_path

    options = workspace_analytics.source_options()
    if source_id and source_id not in {item["id"] for item in options}:
        raise HTTPException(status_code=404, detail="Unknown source")
    fields = ("record_id", "source_id", "municipality_id", "latitude", "longitude",
              "processed_description", "original_description", "description")
    records = [{key: row.get(key) for key in fields} for row in _records()]
    summary = workspace_analytics.summarize(json.dumps(records, default=str, sort_keys=True), source_id, load_taxonomy()["taxonomy_version"])
    active = None
    if default_path().is_file():
        try:
            active = Registry().active()
        except (ValueError, OSError, sqlite3.Error):
            active = None
    manifest = active["manifest"] if active else {}
    models = [{"id": "rules", "label": "Rule baseline"}]
    if active and workspace_analytics.supports_model(active):
        models.append({"id": manifest["model_id"], "label": manifest["model_version"]})
    return {
        **summary, "sources": options,
        "models": models,
        "active_model": {"id": manifest.get("model_id"), "version": manifest.get("model_version"),
                         "evaluations": manifest.get("evaluation_results", [])} if active else None,
        "review_activity": workspace_analytics.review_activity(db_path()),
    }


@app.get("/api/v1/permits")
def permits(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    municipality_id: str | None = None,
    source_id: str | None = None,
    query: str = Query(default="", max_length=300),
):
    protected = managed_ids()
    records = [r for r in _records() if r.get("record_id") not in protected]
    needle = query.casefold().strip()
    matching = [
        _public_permit(row)
        for row in records
        if (municipality_id is None or row.get("municipality_id") == municipality_id)
        and (source_id is None or row.get("source_id") == source_id)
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


def _validated_annotation(request: AnnotationRequest, require_permit=True):
    taxonomy = load_taxonomy()
    scope_ids = {
        item["id"]
        for item in taxonomy["scopes"]
        if item.get("status", "active") == "active"
    }
    trade_ids = set(taxonomy["trades"])
    if request.primary_scope is not None and request.primary_scope not in scope_ids:
        raise HTTPException(status_code=422, detail="Unknown primary taxonomy scope")
    if any(scope not in scope_ids for scope in request.secondary_scopes):
        raise HTTPException(status_code=422, detail="Unknown secondary taxonomy scope")
    if any(trade not in trade_ids for trade in request.trades):
        raise HTTPException(status_code=422, detail="Unknown trade label")
    if (
        request.construction_lifecycle is not None
        and request.construction_lifecycle not in taxonomy["lifecycle"]
    ):
        raise HTTPException(status_code=422, detail="Unknown lifecycle label")
    if (
        request.building_use is not None
        and request.building_use not in taxonomy["building_use"]
    ):
        raise HTTPException(status_code=422, detail="Unknown building use label")
    if require_permit:
        _permit(request.record_id)
    if request.insufficient_information:
        request.primary_scope = None
        request.secondary_scopes = []
        request.trades = []
        request.construction_lifecycle = None
        request.building_use = None
    return {
        **request.model_dump(exclude={"reason"}),
        "taxonomy_version": taxonomy["taxonomy_version"],
    }


@app.post("/api/v1/reviews")
def create_review(request: AnnotationRequest):
    payload = _validated_annotation(request)
    try:
        return save_annotation(payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/v1/review-tasks", dependencies=[Depends(_admin)])
def create_review_task(request: ReviewTaskRequest):
    permit = _permit(request.record_id)
    taxonomy = load_taxonomy()
    if request.category and request.category not in {
        s["id"] for s in taxonomy["scopes"]
    }:
        raise HTTPException(status_code=422, detail="Unknown priority category")
    description = permit.get("processed_description") or normalize_text(
        permit.get("original_description") or permit.get("description") or ""
    )
    if not description:
        raise HTTPException(
            status_code=422, detail="A review task requires a description"
        )
    signals = request.model_dump(
        include={"confidence", "novelty", "disagreement", "conflict", "category"}
    )
    return _workflow(
        workflow.create_task,
        request.record_id,
        str(permit.get("municipality_id") or "unknown"),
        description,
        taxonomy["taxonomy_version"],
        request.reviewers,
        request.adjudicator,
        signals,
    )


@app.get("/api/v1/review-queue", dependencies=[Depends(_admin)])
def review_queue():
    return workflow.queue()


@app.get("/api/v1/review-agreement", dependencies=[Depends(_admin)])
def review_agreement():
    return workflow.agreement()


@app.get("/api/v1/review-tasks")
def assigned_tasks(
    reviewer_id: str = Query(min_length=1, max_length=120),
    pending_only: bool = True,
    authenticated: str = Depends(_reviewer),
):
    _same_reviewer(reviewer_id, authenticated)
    tasks = workflow.queue(reviewer_id)
    items = []
    for task in tasks:
        item = _workflow(workflow.blind_task, task["record_id"], reviewer_id, False)
        if pending_only and (
            item["submitted"]
            or task["status"] in ("gold_locked", "adjudicated")
            or (item["role"] == "adjudicator" and task["status"] == "awaiting_reviews")
        ):
            continue
        items.append(item)
    return {"items": items}


@app.get("/api/v1/review-tasks/{record_id}")
def assigned_task(
    record_id: str,
    reviewer_id: str = Query(min_length=1, max_length=120),
    authenticated: str = Depends(_reviewer),
):
    _same_reviewer(reviewer_id, authenticated)
    return _workflow(workflow.blind_task, record_id, reviewer_id)


@app.post("/api/v1/review-tasks/{record_id}/submissions")
def submit_review(
    record_id: str, request: AnnotationRequest, authenticated: str = Depends(_reviewer)
):
    _same_reviewer(request.reviewer_id, authenticated)
    if record_id != request.record_id:
        raise HTTPException(status_code=422, detail="Record IDs differ")
    payload = _validated_annotation(request, require_permit=False)
    return _workflow(workflow.submit, record_id, request.reviewer_id, payload)


@app.post("/api/v1/review-tasks/{record_id}/reassign", dependencies=[Depends(_admin)])
def reassign_review(record_id: str, request: ReassignmentRequest):
    return _workflow(
        workflow.reassign,
        record_id,
        request.previous_reviewer,
        request.new_reviewer,
        request.reason,
    )


@app.get("/api/v1/review-tasks/{record_id}/adjudication")
def view_adjudication(
    record_id: str,
    reviewer_id: str = Query(min_length=1, max_length=120),
    authenticated: str = Depends(_reviewer),
):
    _same_reviewer(reviewer_id, authenticated)
    return _workflow(workflow.adjudication_view, record_id, reviewer_id)


@app.post("/api/v1/review-tasks/{record_id}/adjudication")
def adjudicate_review(
    record_id: str,
    request: AdjudicationRequest,
    authenticated: str = Depends(_reviewer),
):
    _same_reviewer(request.reviewer_id, authenticated)
    if record_id != request.record_id:
        raise HTTPException(status_code=422, detail="Record IDs differ")
    payload = _validated_annotation(request, require_permit=False)
    return _workflow(
        workflow.adjudicate, record_id, request.reviewer_id, payload, request.reason
    )


@app.post("/api/v1/review-tasks/{record_id}/lock-gold")
def lock_gold(
    record_id: str, request: ReviewerAction, authenticated: str = Depends(_reviewer)
):
    _same_reviewer(request.reviewer_id, authenticated)
    return _workflow(workflow.lock_gold, record_id, request.reviewer_id)


@app.post("/api/v1/review-exports", dependencies=[Depends(_admin)])
def create_review_export(request: ReviewExportRequest):
    return _workflow(
        workflow.snapshot_export, request.version, _records(), request.gold
    )


@app.get("/api/v1/reviews/export")
def export_reviews():
    return {
        "annotation_status": "approved legacy annotations only",
        "items": legacy_export(),
    }


def _spreadsheet_cell(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if text.lstrip().startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
        return "'" + text
    return text


@app.get("/api/v1/reviews/export.csv")
def export_reviews_csv():
    columns = (
        "record_id",
        "annotation_id",
        "reviewer_id",
        "annotation_status",
        "primary_scope",
        "secondary_scopes",
        "trades",
        "construction_lifecycle",
        "building_use",
        "reviewer_notes",
        "created_at",
    )
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns, lineterminator="\r\n")
    writer.writeheader()
    for item in legacy_export():
        writer.writerow({key: _spreadsheet_cell(item.get(key, "")) for key in columns})
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=approved-reviews.csv"},
    )
