"""Local, transactional model registry with explicit promotion and rollback."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .core import ROOT

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Name = Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")]
SplitMethod = Literal[
    "city_held_out",
    "leave-one-municipality-out",
    "random",
    "temporal",
    "grouped",
    "other",
]
CITY_METHODS = {"city_held_out", "leave-one-municipality-out"}


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class SplitManifest(StrictModel):
    method: SplitMethod
    source_fingerprint: Digest
    seed: int | None = None
    reference: str | None = None


class Evaluation(StrictModel):
    split_type: SplitMethod
    metric: Name
    value: float
    n: int = Field(gt=0)
    held_out_municipality: Name | None = None

    @model_validator(mode="after")
    def require_city(self):
        if self.split_type in CITY_METHODS and not self.held_out_municipality:
            raise ValueError("city-held-out evaluation requires a municipality")
        return self


class ModelManifest(StrictModel):
    model_id: Name
    model_family: Name
    model_version: Name
    artifact_checksum: Digest
    training_dataset_version: Name
    split_manifest: SplitManifest
    taxonomy_version: Name
    hyperparameters: dict[str, Any]
    evaluation_results: list[Evaluation]
    calibration_configuration: dict[str, Any]
    parent_model_id: Name | None = None

    @model_validator(mode="after")
    def unique_evaluations(self):
        keys = [
            (e.split_type, e.metric, e.held_out_municipality)
            for e in self.evaluation_results
        ]
        if len(keys) != len(set(keys)):
            raise ValueError(
                "duplicate evaluation metric for the same split and municipality"
            )
        return self


def default_path() -> Path:
    return Path(
        os.getenv(
            "SCOPEATLAS_MODEL_REGISTRY",
            ROOT / "models/registry/generated/registry.sqlite3",
        )
    )


def checksum(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def now() -> str:
    return datetime.now(UTC).isoformat()


class Registry:
    def __init__(self, path: Path | None = None):
        self.path = path or default_path()

    @contextmanager
    def _connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS models (
                    model_id TEXT PRIMARY KEY, family TEXT NOT NULL, version TEXT NOT NULL,
                    manifest TEXT NOT NULL, artifact_path TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('candidate','active','retired','rolled_back')),
                    registered_at TEXT NOT NULL, UNIQUE(family, version)
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_model ON models(status)
                    WHERE status='active';
                CREATE TABLE IF NOT EXISTS events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action TEXT NOT NULL, model_id TEXT NOT NULL REFERENCES models(model_id),
                    previous_model_id TEXT REFERENCES models(model_id),
                    actor TEXT NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
                );
            """)
            yield db
        finally:
            db.close()

    @staticmethod
    def _model(db, model_id: str) -> dict:
        row = db.execute(
            "SELECT * FROM models WHERE model_id=?", (model_id,)
        ).fetchone()
        if row is None:
            raise ValueError(f"Unknown model: {model_id}")
        return {
            "manifest": json.loads(row["manifest"]),
            "artifact_path": row["artifact_path"],
            "promotion_status": row["status"],
            "registered_at": row["registered_at"],
        }

    @staticmethod
    def _verify(model: dict) -> None:
        path = Path(model["artifact_path"])
        if (
            not path.is_file()
            or checksum(path) != model["manifest"]["artifact_checksum"]
        ):
            raise ValueError("Artifact missing or SHA-256 checksum mismatch")

    def register(self, manifest: ModelManifest, artifact: Path) -> dict:
        artifact = artifact.resolve()
        if not artifact.is_file() or checksum(artifact) != manifest.artifact_checksum:
            raise ValueError("Artifact missing or SHA-256 checksum mismatch")
        with self._connection() as db, db:
            db.execute("BEGIN IMMEDIATE")
            if manifest.parent_model_id:
                self._model(db, manifest.parent_model_id)
            try:
                db.execute(
                    "INSERT INTO models VALUES (?,?,?,?,?,?,?)",
                    (
                        manifest.model_id,
                        manifest.model_family,
                        manifest.model_version,
                        manifest.model_dump_json(),
                        str(artifact),
                        "candidate",
                        now(),
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise ValueError(
                    "Model ID or family/version already registered"
                ) from error
            return self._model(db, manifest.model_id)

    def get(self, model_id: str) -> dict:
        with self._connection() as db:
            return self._model(db, model_id)

    def list_models(self) -> list[dict]:
        with self._connection() as db:
            ids = db.execute(
                "SELECT model_id FROM models ORDER BY registered_at, model_id"
            ).fetchall()
            return [self._model(db, row["model_id"]) for row in ids]

    def active(self) -> dict | None:
        with self._connection() as db:
            row = db.execute(
                "SELECT model_id FROM models WHERE status='active'"
            ).fetchone()
            if not row:
                return None
            model = self._model(db, row["model_id"])
            self._verify(model)
            return model

    def verify(self, model_id: str) -> dict:
        model = self.get(model_id)
        self._verify(model)
        return {
            "model_id": model_id,
            "artifact_checksum": model["manifest"]["artifact_checksum"],
            "verified": True,
        }

    @staticmethod
    def _promotion_evidence(manifest: dict) -> None:
        if manifest["split_manifest"]["method"] not in CITY_METHODS or not any(
            result["split_type"] in CITY_METHODS
            and result["held_out_municipality"]
            and result["n"] > 0
            for result in manifest["evaluation_results"]
        ):
            raise ValueError(
                "Promotion requires city-held-out evaluation evidence; random splits alone are insufficient"
            )

    def _transition(self, model_id: str, actor: str, reason: str, action: str) -> dict:
        if not actor.strip() or not reason.strip():
            raise ValueError("Actor and reason are required")
        with self._connection() as db, db:
            db.execute("BEGIN IMMEDIATE")
            model = self._model(db, model_id)
            self._verify(model)
            current = db.execute(
                "SELECT model_id FROM models WHERE status='active'"
            ).fetchone()
            previous = current["model_id"] if current else None
            if action == "promote":
                if model["promotion_status"] != "candidate":
                    raise ValueError("Only candidates can be promoted")
                self._promotion_evidence(model["manifest"])
            else:
                if (
                    not previous
                    or previous == model_id
                    or model["promotion_status"] not in {"retired", "rolled_back"}
                ):
                    raise ValueError(
                        "Rollback requires a previously active, currently inactive model"
                    )
                if not db.execute(
                    "SELECT 1 FROM events WHERE model_id=? LIMIT 1", (model_id,)
                ).fetchone():
                    raise ValueError("Rollback target has no activation history")
            if previous:
                db.execute(
                    "UPDATE models SET status=? WHERE model_id=?",
                    ("retired" if action == "promote" else "rolled_back", previous),
                )
            db.execute(
                "UPDATE models SET status='active' WHERE model_id=?", (model_id,)
            )
            db.execute(
                "INSERT INTO events(action,model_id,previous_model_id,actor,reason,created_at) VALUES (?,?,?,?,?,?)",
                (action, model_id, previous, actor, reason, now()),
            )
            return self._model(db, model_id)

    def promote(self, model_id: str, actor: str, reason: str) -> dict:
        return self._transition(model_id, actor, reason, "promote")

    def rollback(self, model_id: str, actor: str, reason: str) -> dict:
        return self._transition(model_id, actor, reason, "rollback")

    def history(self) -> list[dict]:
        with self._connection() as db:
            return [
                dict(row)
                for row in db.execute("SELECT * FROM events ORDER BY event_id")
            ]

    def compare(self, left_id: str, right_id: str) -> dict:
        left, right = self.get(left_id)["manifest"], self.get(right_id)["manifest"]
        comparable = all(
            left[key] == right[key]
            for key in (
                "training_dataset_version",
                "split_manifest",
                "taxonomy_version",
            )
        )

        def index(manifest):
            return {
                (e["split_type"], e["metric"], e["held_out_municipality"]): e
                for e in manifest["evaluation_results"]
            }

        a, b = index(left), index(right)
        metrics = []
        for key in sorted(a.keys() | b.keys(), key=lambda k: (k[0], k[1], k[2] or "")):
            x, y = a.get(key), b.get(key)
            same_support = bool(x and y and x["n"] == y["n"])
            metrics.append(
                {
                    "split_type": key[0],
                    "metric": key[1],
                    "held_out_municipality": key[2],
                    "left": x,
                    "right": y,
                    "delta_right_minus_left": y["value"] - x["value"]
                    if comparable and same_support
                    else None,
                }
            )
        return {
            "left_id": left_id,
            "right_id": right_id,
            "comparable": comparable,
            "configuration": {
                key: {"left": left[key], "right": right[key]}
                for key in (
                    "model_family",
                    "hyperparameters",
                    "calibration_configuration",
                )
            },
            "metrics": metrics,
        }
