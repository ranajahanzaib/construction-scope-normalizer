"""Assigned, independent review and immutable annotation exports."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from collections import Counter, defaultdict
from datetime import UTC, datetime

from .review_store import database, legacy_approved


class WorkflowError(ValueError):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def _now():
    return datetime.now(UTC).isoformat()


def issue_credential(reviewer_id):
    if not reviewer_id or reviewer_id != reviewer_id.strip() or len(reviewer_id) > 120:
        raise WorkflowError("Invalid reviewer identifier", 422)
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    with database() as db:
        db.execute(
            "INSERT OR REPLACE INTO review_credentials VALUES (?,?,?)",
            (reviewer_id, digest, _now()),
        )
    return token


def revoke_credential(reviewer_id):
    with database() as db:
        db.execute("DELETE FROM review_credentials WHERE reviewer_id=?", (reviewer_id,))


def authenticate(token):
    digest = hashlib.sha256(token.encode()).hexdigest()
    with database() as db:
        row = db.execute(
            "SELECT reviewer_id FROM review_credentials WHERE token_hash=?", (digest,)
        ).fetchone()
    return row["reviewer_id"] if row else None


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def export_jsonl(items):
    return "".join(_json(item) + "\n" for item in items)


def _task(db, record_id):
    task = db.execute(
        "SELECT * FROM review_tasks WHERE record_id=?", (record_id,)
    ).fetchone()
    if not task:
        raise WorkflowError("Review task not found", 404)
    return task


def _role(db, record_id, reviewer_id):
    row = db.execute(
        "SELECT role FROM review_assignments WHERE record_id=? AND reviewer_id=?",
        (record_id, reviewer_id),
    ).fetchone()
    if not row:
        raise WorkflowError("Reviewer is not assigned to this task", 403)
    return row["role"]


def _submissions(db, record_id):
    return [
        {
            **json.loads(row["payload"]),
            "reviewer_id": row["reviewer_id"],
            "created_at": row["created_at"],
        }
        for row in db.execute(
            "SELECT * FROM review_submissions WHERE record_id=? ORDER BY reviewer_id",
            (record_id,),
        )
    ]


def _signature(item):
    return (
        item.get("primary_scope"),
        tuple(sorted(set(item.get("secondary_scopes", [])))),
        tuple(sorted(set(item.get("trades", [])))),
        item.get("construction_lifecycle"),
        item.get("building_use"),
        bool(item.get("insufficient_information")),
    )


def _resolution(db, task):
    rid = task["record_id"]
    submissions = _submissions(db, rid)
    adjudication = db.execute(
        "SELECT * FROM review_adjudications WHERE record_id=?", (rid,)
    ).fetchone()
    if adjudication:
        return "adjudicated", json.loads(adjudication["payload"]), submissions
    if len(submissions) < 2:
        return "awaiting_reviews", None, submissions
    if _signature(submissions[0]) == _signature(submissions[1]):
        return "agreed", submissions[0], submissions
    return "needs_adjudication", None, submissions


def create_task(
    record_id,
    municipality_id,
    description,
    taxonomy_version,
    reviewers,
    adjudicator,
    signals,
):
    identities = [*reviewers, adjudicator]
    if (
        len(reviewers) != 2
        or len(set(identities)) != 3
        or any(not x or x != x.strip() for x in identities)
    ):
        raise WorkflowError(
            "Two distinct reviewers and a separate adjudicator are required", 422
        )
    for key in ("confidence", "novelty", "disagreement"):
        value = signals.get(key)
        if value is not None and not 0 <= value <= 1:
            raise WorkflowError(f"{key} must be between zero and one", 422)
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        for identity in identities:
            if not db.execute(
                "SELECT 1 FROM review_credentials WHERE reviewer_id=?", (identity,)
            ).fetchone():
                raise WorkflowError(
                    "All assigned identities need active credentials", 422
                )
        if db.execute(
            "SELECT 1 FROM review_tasks WHERE record_id=?", (record_id,)
        ).fetchone():
            raise WorkflowError("Review task already exists")
        db.execute(
            "INSERT INTO review_tasks VALUES (?,?,?,?,?,?,NULL,NULL)",
            (
                record_id,
                municipality_id,
                taxonomy_version,
                description,
                _json(signals),
                _now(),
            ),
        )
        db.executemany(
            "INSERT INTO review_assignments VALUES (?,?,?)",
            [(record_id, r, "reviewer") for r in reviewers]
            + [(record_id, adjudicator, "adjudicator")],
        )
    return {"record_id": record_id, "status": "awaiting_reviews"}


def submit(record_id, reviewer_id, payload):
    if payload.get("annotation_status") != "approved":
        raise WorkflowError(
            "Independent submissions must be final approved annotations", 422
        )
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        task = _task(db, record_id)
        if _role(db, record_id, reviewer_id) != "reviewer":
            raise WorkflowError(
                "Only assigned reviewers may submit independent annotations", 403
            )
        if task["gold_locked_at"]:
            raise WorkflowError("Gold records are locked")
        if db.execute(
            "SELECT 1 FROM review_submissions WHERE record_id=? AND reviewer_id=?",
            (record_id, reviewer_id),
        ).fetchone():
            raise WorkflowError("Independent submissions cannot be changed")
        if payload["taxonomy_version"] != task["taxonomy_version"]:
            raise WorkflowError("Task taxonomy version differs from the submission")
        db.execute(
            "INSERT INTO review_submissions VALUES (?,?,?,?)",
            (record_id, reviewer_id, _json(payload), _now()),
        )
        status, _, _ = _resolution(db, task)
    return {"record_id": record_id, "status": status, "submitted": True}


def reassign(record_id, previous, replacement, reason):
    if not reason.strip() or not replacement or replacement != replacement.strip():
        raise WorkflowError("A replacement identity and reason are required", 422)
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        task = _task(db, record_id)
        role = _role(db, record_id, previous)
        if (
            task["gold_locked_at"]
            or db.execute(
                "SELECT 1 FROM review_adjudications WHERE record_id=?", (record_id,)
            ).fetchone()
        ):
            raise WorkflowError("Finalized tasks cannot be reassigned")
        if db.execute(
            "SELECT 1 FROM review_submissions WHERE record_id=? AND reviewer_id=?",
            (record_id, previous),
        ).fetchone():
            raise WorkflowError("A submitted review cannot be reassigned")
        if db.execute(
            "SELECT 1 FROM review_assignments WHERE record_id=? AND reviewer_id=?",
            (record_id, replacement),
        ).fetchone():
            raise WorkflowError("Replacement is already assigned")
        if db.execute(
            """SELECT 1 FROM review_assignment_changes WHERE record_id=?
               AND (previous_reviewer=? OR new_reviewer=?)""",
            (record_id, replacement, replacement),
        ).fetchone():
            raise WorkflowError(
                "A previously assigned identity cannot rejoin this task"
            )
        if not db.execute(
            "SELECT 1 FROM review_credentials WHERE reviewer_id=?", (replacement,)
        ).fetchone():
            raise WorkflowError("Replacement needs an active credential", 422)
        db.execute(
            "DELETE FROM review_assignments WHERE record_id=? AND reviewer_id=?",
            (record_id, previous),
        )
        db.execute(
            "INSERT INTO review_assignments VALUES (?,?,?)",
            (record_id, replacement, role),
        )
        db.execute(
            "INSERT INTO review_assignment_changes VALUES (NULL,?,?,?,?,?)",
            (record_id, previous, replacement, reason.strip(), _now()),
        )
    return {"record_id": record_id, "role": role, "reviewer_id": replacement}


def adjudication_view(record_id, reviewer_id):
    with database() as db:
        task = _task(db, record_id)
        if _role(db, record_id, reviewer_id) != "adjudicator":
            raise WorkflowError(
                "Only the assigned adjudicator may view independent submissions", 403
            )
        status, _, submissions = _resolution(db, task)
        if len(submissions) != 2:
            raise WorkflowError("Both independent submissions are required")
        return {
            "record_id": record_id,
            "status": status,
            "submissions": submissions,
            "agreement": agreement_report([submissions]),
            "gold_locked": bool(task["gold_locked_at"]),
        }


def adjudicate(record_id, reviewer_id, payload, reason):
    if payload.get("annotation_status") != "approved":
        raise WorkflowError("Adjudications must be final approved annotations", 422)
    if not reason.strip():
        raise WorkflowError("An adjudication reason is required", 422)
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        task = _task(db, record_id)
        if _role(db, record_id, reviewer_id) != "adjudicator":
            raise WorkflowError("Only the assigned adjudicator may adjudicate", 403)
        status, _, submissions = _resolution(db, task)
        if task["gold_locked_at"] or status == "adjudicated":
            raise WorkflowError(
                "Finalized adjudications and gold records cannot be changed"
            )
        if len(submissions) != 2:
            raise WorkflowError("Both independent submissions are required")
        if payload["taxonomy_version"] != task["taxonomy_version"]:
            raise WorkflowError("Task taxonomy version differs from the adjudication")
        db.execute(
            "INSERT INTO review_adjudications VALUES (?,?,?,?,?)",
            (record_id, reviewer_id, _json(payload), reason.strip(), _now()),
        )
    return {"record_id": record_id, "status": "adjudicated"}


def lock_gold(record_id, reviewer_id):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        task = _task(db, record_id)
        if _role(db, record_id, reviewer_id) != "adjudicator":
            raise WorkflowError("Only the assigned adjudicator may lock gold", 403)
        status, result, _ = _resolution(db, task)
        if task["gold_locked_at"] or result is None:
            raise WorkflowError("Gold must be resolved and not already locked")
        if db.execute(
            "SELECT 1 FROM review_training_releases WHERE record_id=?", (record_id,)
        ).fetchone():
            raise WorkflowError(
                "Records already released for training cannot be locked as gold"
            )
        db.execute(
            "UPDATE review_tasks SET gold_locked_at=?, gold_locked_by=? WHERE record_id=?",
            (_now(), reviewer_id, record_id),
        )
    return {"record_id": record_id, "status": "gold_locked", "resolution": status}


def blind_task(record_id, reviewer_id, include_description=True):
    with database() as db:
        task = _task(db, record_id)
        role = _role(db, record_id, reviewer_id)
        submitted = bool(
            db.execute(
                "SELECT 1 FROM review_submissions WHERE record_id=? AND reviewer_id=?",
                (record_id, reviewer_id),
            ).fetchone()
        )
        result = {
            "record_id": record_id,
            "taxonomy_version": task["taxonomy_version"],
            "role": role,
            "submitted": submitted,
        }
        if include_description:
            result["description"] = task["description"]
        return result


def _kappa(a, b):
    n = len(a)
    if not n:
        return None
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[k] * cb[k] for k in ca.keys() | cb.keys()) / (n * n)
    return (observed - expected) / (1 - expected) if expected < 1 else None


def agreement_report(pairs):
    if not pairs:
        return {"status": "unavailable", "n": 0}
    a, b = [p[0] for p in pairs], [p[1] for p in pairs]
    primary_a = [x.get("primary_scope") for x in a]
    primary_b = [x.get("primary_scope") for x in b]

    def jaccard(field):
        scores = []
        for x, y in pairs:
            left, right = set(x.get(field, [])), set(y.get(field, []))
            scores.append(
                len(left & right) / len(left | right) if left | right else 1.0
            )
        return sum(scores) / len(scores)

    return {
        "status": "evaluated",
        "n": len(pairs),
        "primary_agreement": sum(
            x == y for x, y in zip(primary_a, primary_b, strict=True)
        )
        / len(pairs),
        "primary_cohen_kappa": _kappa(primary_a, primary_b),
        "secondary_jaccard": jaccard("secondary_scopes"),
        "trade_jaccard": jaccard("trades"),
        "insufficient_agreement": sum(
            bool(x.get("insufficient_information"))
            == bool(y.get("insufficient_information"))
            for x, y in pairs
        )
        / len(pairs),
    }


def agreement():
    with database() as db:
        pairs, by_pair = [], defaultdict(list)
        for task in db.execute("SELECT record_id FROM review_tasks ORDER BY record_id"):
            submissions = _submissions(db, task["record_id"])
            if len(submissions) == 2:
                pairs.append(submissions)
                by_pair[tuple(s["reviewer_id"] for s in submissions)].append(
                    submissions
                )
    return {
        "overall": agreement_report(pairs),
        "reviewer_pairs": [
            {"reviewers": list(key), **agreement_report(value)}
            for key, value in sorted(by_pair.items())
        ],
    }


def queue(reviewer_id=None):
    with database() as db:
        tasks = db.execute("SELECT * FROM review_tasks ORDER BY record_id").fetchall()
        signals = {t["record_id"]: json.loads(t["signals"]) for t in tasks}
        cities = Counter(t["municipality_id"] for t in tasks)
        categories = Counter(
            s.get("category") for s in signals.values() if s.get("category")
        )
        result = []
        for task in tasks:
            rid = task["record_id"]
            if (
                reviewer_id is not None
                and not db.execute(
                    "SELECT 1 FROM review_assignments WHERE record_id=? AND reviewer_id=?",
                    (rid, reviewer_id),
                ).fetchone()
            ):
                continue
            status, _, submissions = _resolution(db, task)
            s = signals[rid]
            factors = {}
            if s.get("confidence") is not None:
                factors["low_confidence"] = 1 - s["confidence"]
            for key in ("novelty", "disagreement"):
                if s.get(key) is not None:
                    factors[key] = s[key]
            if s.get("conflict") is not None:
                factors["conflict"] = float(s["conflict"])
            if s.get("category"):
                factors["rare_category"] = 1 / categories[s["category"]]
            factors["underrepresented_city"] = 1 / cities[task["municipality_id"]]
            result.append(
                {
                    "record_id": rid,
                    "municipality_id": task["municipality_id"],
                    "status": "gold_locked" if task["gold_locked_at"] else status,
                    "submission_count": len(submissions),
                    "priority": sum(factors.values()) / len(factors),
                    "priority_factors": factors,
                }
            )
    return sorted(result, key=lambda r: (-r["priority"], r["record_id"]))


def approved_rows(db, gold=False):
    result = [] if gold else legacy_approved(db)
    for task in db.execute("SELECT * FROM review_tasks ORDER BY record_id"):
        if bool(task["gold_locked_at"]) != gold:
            continue
        status, payload, submissions = _resolution(db, task)
        if payload is None:
            continue
        adjudication = db.execute(
            "SELECT reviewer_id, reason, created_at FROM review_adjudications WHERE record_id=?",
            (task["record_id"],),
        ).fetchone()
        result.append(
            {
                **payload,
                "record_id": task["record_id"],
                "taxonomy_version": task["taxonomy_version"],
                "annotation_status": "approved",
                "review_status": status,
                "review_provenance": {
                    "reviewers": [s["reviewer_id"] for s in submissions],
                    "adjudicator": adjudication["reviewer_id"]
                    if adjudication
                    else None,
                    "reason": adjudication["reason"] if adjudication else None,
                    "adjudicated_at": adjudication["created_at"]
                    if adjudication
                    else None,
                    "gold_locked_at": task["gold_locked_at"],
                    "gold_locked_by": task["gold_locked_by"],
                },
            }
        )
    return sorted(result, key=lambda r: r["record_id"])


def record_training_release(db, rows):
    db.executemany(
        "INSERT OR IGNORE INTO review_training_releases VALUES (?,?)",
        [(r["record_id"], _now()) for r in rows],
    )


def snapshot_export(version, records, gold=False):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", version):
        raise WorkflowError("Invalid dataset version", 422)
    kind = "gold" if gold else "training"
    by_id = {r["record_id"]: r for r in records}
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute(
            "SELECT document FROM review_exports WHERE version=? AND kind=?",
            (version, kind),
        ).fetchone()
        if existing:
            return json.loads(existing["document"])
        items = []
        for annotation in approved_rows(db, gold):
            permit = by_id.get(annotation["record_id"])
            task = db.execute(
                "SELECT * FROM review_tasks WHERE record_id=?",
                (annotation["record_id"],),
            ).fetchone()
            if task:
                permit = {
                    "processed_description": task["description"],
                    "municipality_id": task["municipality_id"],
                }
            if permit is None:
                continue
            items.append(
                {
                    **annotation,
                    "description": permit.get("processed_description")
                    or permit.get("description")
                    or permit.get("original_description")
                    or "",
                    "municipality_id": permit.get("municipality_id"),
                    "scope_id": annotation.get("primary_scope"),
                    "dataset_version": version,
                    "dataset_kind": kind,
                }
            )
        digest = hashlib.sha256(export_jsonl(items).encode()).hexdigest()
        document = {
            "manifest": {
                "version": version,
                "kind": kind,
                "sha256": digest,
                "record_count": len(items),
                "created_at": _now(),
            },
            "items": items,
        }
        if not gold:
            record_training_release(db, items)
        db.execute(
            "INSERT INTO review_exports VALUES (?,?,?)",
            (version, kind, _json(document)),
        )
    return document
