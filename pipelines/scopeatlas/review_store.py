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
    db.execute("PRAGMA foreign_keys=ON")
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
    columns = {row["name"] for row in db.execute("PRAGMA table_info(annotation_history)")}
    for name in ("construction_lifecycle", "building_use"):
        if name not in columns:
            db.execute(f"ALTER TABLE annotation_history ADD COLUMN {name} TEXT")
    db.executescript("""
      CREATE TABLE IF NOT EXISTS review_tasks (
        record_id TEXT PRIMARY KEY, municipality_id TEXT NOT NULL,
        taxonomy_version TEXT NOT NULL, description TEXT NOT NULL, signals TEXT NOT NULL, created_at TEXT NOT NULL,
        gold_locked_at TEXT, gold_locked_by TEXT
      );
      CREATE TABLE IF NOT EXISTS review_assignments (
        record_id TEXT NOT NULL REFERENCES review_tasks(record_id),
        reviewer_id TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('reviewer','adjudicator')),
        PRIMARY KEY(record_id, reviewer_id)
      );
      CREATE TABLE IF NOT EXISTS review_submissions (
        record_id TEXT NOT NULL, reviewer_id TEXT NOT NULL, payload TEXT NOT NULL,
        created_at TEXT NOT NULL, PRIMARY KEY(record_id, reviewer_id),
        FOREIGN KEY(record_id, reviewer_id) REFERENCES review_assignments(record_id, reviewer_id)
      );
      CREATE TABLE IF NOT EXISTS review_adjudications (
        record_id TEXT PRIMARY KEY, reviewer_id TEXT NOT NULL, payload TEXT NOT NULL,
        reason TEXT NOT NULL, created_at TEXT NOT NULL,
        FOREIGN KEY(record_id, reviewer_id) REFERENCES review_assignments(record_id, reviewer_id)
      );
      CREATE TABLE IF NOT EXISTS review_exports (
        version TEXT NOT NULL, kind TEXT NOT NULL, document TEXT NOT NULL,
        PRIMARY KEY(version, kind)
      );
      CREATE TABLE IF NOT EXISTS review_training_releases (
        record_id TEXT PRIMARY KEY, released_at TEXT NOT NULL
      );
      CREATE TABLE IF NOT EXISTS review_credentials (
        reviewer_id TEXT PRIMARY KEY, token_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL
      );
      CREATE TABLE IF NOT EXISTS review_assignment_changes (
        change_id INTEGER PRIMARY KEY, record_id TEXT NOT NULL REFERENCES review_tasks(record_id),
        previous_reviewer TEXT NOT NULL, new_reviewer TEXT NOT NULL, reason TEXT NOT NULL,
        created_at TEXT NOT NULL
      );
    """)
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
        db.execute("BEGIN IMMEDIATE")
        if db.execute(
            "SELECT 1 FROM review_tasks WHERE record_id=?", (saved["record_id"],)
        ).fetchone():
            raise ValueError("Managed records require assigned review submissions")
        db.execute(
            """INSERT INTO annotation_history
               (annotation_id, record_id, reviewer_id, taxonomy_version, primary_scope,
                secondary_scopes, trades, evidence_spans, reviewer_notes,
                insufficient_information, annotation_status, created_at,
                construction_lifecycle, building_use) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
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
                saved.get("construction_lifecycle"),
                saved.get("building_use"),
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
        "construction_lifecycle": row["construction_lifecycle"],
        "building_use": row["building_use"],
        "evidence_spans": json.loads(row["evidence_spans"]),
        "reviewer_notes": row["reviewer_notes"],
        "insufficient_information": bool(row["insufficient_information"]),
        "annotation_status": row["annotation_status"],
        "created_at": row["created_at"],
    }


def history(record_id: str, limit: int = 100) -> list[dict[str, Any]]:
    with database() as db:
        found = db.execute(
            """SELECT * FROM annotation_history WHERE record_id=?
               AND NOT EXISTS (SELECT 1 FROM review_tasks t WHERE t.record_id=annotation_history.record_id)
               ORDER BY created_at DESC LIMIT ?""",
            (record_id, limit),
        ).fetchall()
    return [serialize(row) for row in found]


def recent(limit: int = 20) -> list[dict[str, Any]]:
    with database() as db:
        found = db.execute(
            """SELECT * FROM annotation_history
               WHERE NOT EXISTS (SELECT 1 FROM review_tasks t WHERE t.record_id=annotation_history.record_id)
               ORDER BY created_at DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    return [serialize(row) for row in found]


def approved_export() -> list[dict[str, Any]]:
    from .review_workflow import approved_rows, record_training_release

    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = approved_rows(db)
        record_training_release(db, rows)
        return rows


def legacy_export():
    from .review_workflow import record_training_release

    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = legacy_approved(db)
        record_training_release(db, rows)
        return rows


def managed_ids():
    with database() as db:
        return {
            row["record_id"] for row in db.execute("SELECT record_id FROM review_tasks")
        }


def legacy_approved(db):
    found = db.execute("""
      SELECT * FROM (
        SELECT a.*, ROW_NUMBER() OVER (PARTITION BY record_id ORDER BY created_at DESC, annotation_id DESC) AS rank
        FROM annotation_history a WHERE annotation_status='approved'
        AND NOT EXISTS (SELECT 1 FROM review_tasks t WHERE t.record_id=a.record_id)
      ) WHERE rank=1 ORDER BY record_id
    """).fetchall()
    return [serialize(row) for row in found]
