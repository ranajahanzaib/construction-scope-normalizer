from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from .core import ROOT


def db_path() -> Path:
    return Path(
        os.getenv(
            "SCOPEATLAS_REVIEWS_DB",
            ROOT / "datasets/annotations/review-history.sqlite3",
        )
    )


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS annotation_history (
      annotation_id TEXT PRIMARY KEY, record_id TEXT NOT NULL, reviewer_id TEXT NOT NULL,
      taxonomy_version TEXT NOT NULL, primary_scope TEXT,
      secondary_scopes TEXT NOT NULL, trades TEXT NOT NULL, evidence_spans TEXT NOT NULL,
      reviewer_notes TEXT NOT NULL, insufficient_information INTEGER NOT NULL,
      annotation_status TEXT NOT NULL CHECK(annotation_status IN ('draft','approved')),
      created_at TEXT NOT NULL
    )""")
    db.execute(
        "CREATE INDEX IF NOT EXISTS annotation_history_record ON annotation_history(record_id,created_at DESC)"
    )
    return db


@contextmanager
def database():
    db = connect()
    try:
        with db:
            yield db
    finally:
        db.close()


def save_annotation(item: dict[str, Any]) -> dict[str, Any]:
    saved = {
        **item,
        "annotation_id": str(uuid4()),
        "created_at": datetime.now(UTC).isoformat(),
    }
    with database() as db:
        db.execute(
            """INSERT INTO annotation_history VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                saved["annotation_id"],
                saved["record_id"],
                saved["reviewer_id"],
                saved["taxonomy_version"],
                saved["primary_scope"],
                json.dumps(saved["secondary_scopes"]),
                json.dumps(saved["trades"]),
                json.dumps(saved["evidence_spans"]),
                saved["reviewer_notes"],
                int(saved["insufficient_information"]),
                saved["annotation_status"],
                saved["created_at"],
            ),
        )
    return saved


def serialize(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "annotation_id": row["annotation_id"],
        "record_id": row["record_id"],
        "reviewer_id": row["reviewer_id"],
        "taxonomy_version": row["taxonomy_version"],
        "primary_scope": row["primary_scope"],
        "secondary_scopes": json.loads(row["secondary_scopes"]),
        "trades": json.loads(row["trades"]),
        "evidence_spans": json.loads(row["evidence_spans"]),
        "reviewer_notes": row["reviewer_notes"],
        "insufficient_information": bool(row["insufficient_information"]),
        "annotation_status": row["annotation_status"],
        "created_at": row["created_at"],
    }


def history(record_id: str, limit: int = 100) -> list[dict[str, Any]]:
    with database() as db:
        found = db.execute(
            "SELECT * FROM annotation_history WHERE record_id=? ORDER BY created_at DESC LIMIT ?",
            (record_id, limit),
        ).fetchall()
    return [serialize(row) for row in found]


def recent(limit: int = 20) -> list[dict[str, Any]]:
    with database() as db:
        found = db.execute(
            "SELECT * FROM annotation_history ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [serialize(row) for row in found]


def approved_export() -> list[dict[str, Any]]:
    with database() as db:
        found = db.execute(
            "SELECT * FROM annotation_history WHERE annotation_status='approved' ORDER BY created_at"
        ).fetchall()
    return [serialize(row) for row in found]
