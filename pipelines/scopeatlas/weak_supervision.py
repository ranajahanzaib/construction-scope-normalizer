"""Transparent, conservative weak labels for canonical permit records."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

from .core import load_taxonomy, normalize_text
from .preprocessing import is_negated, normalize_with_offsets, original_span
from .taxonomy_schema import scope_terms

DEFAULT_CONFIG = Path(__file__).with_name("weak_supervision.json")


def load_config(path: Path = DEFAULT_CONFIG) -> dict[str, Any]:
    config = json.loads(path.read_text())
    taxonomy = load_taxonomy()
    if config.get("taxonomy_version") != taxonomy["taxonomy_version"]:
        raise ValueError("weak supervision taxonomy version does not match")
    if not config.get("version"):
        raise ValueError("weak supervision config needs a version")
    if not isinstance(config.get("use_taxonomy_phrases"), bool):
        raise TypeError("use_taxonomy_phrases must be a boolean")
    valid_scopes = {
        node["id"] for node in taxonomy["scopes"] if node.get("status", "active") == "active"
    } - {"other.unknown"}
    seen = set()
    for kind in ("keyword_rules", "crosswalks"):
        if not isinstance(config.get(kind), list):
            raise TypeError(f"{kind} must be a list")
        for rule in config[kind]:
            rule_id = rule.get("id")
            if (
                not isinstance(rule_id, str)
                or not rule_id
                or rule_id in seen
                or rule_id.startswith("taxonomy:")
            ):
                raise ValueError(
                    "rule IDs must be unique and cannot start with taxonomy:"
                )
            seen.add(rule_id)
            if rule.get("scope_id") not in valid_scopes:
                raise ValueError(f"unknown scope in {rule_id}")
            values = rule.get("phrases" if kind == "keyword_rules" else "values")
            if (
                not isinstance(values, list)
                or not values
                or any(
                    not isinstance(value, str) or not normalize_text(value)
                    for value in values
                )
            ):
                raise ValueError(f"empty or invalid phrases in {rule_id}")
            if kind == "crosswalks" and (
                not rule.get("municipality_id")
                or rule.get("field") not in {"permit_type", "work_type"}
            ):
                raise ValueError(f"invalid municipality or source field in {rule_id}")
    phrases = config.get("abstain_phrases")
    if not isinstance(phrases, list) or any(
        not isinstance(value, str) or not normalize_text(value) for value in phrases
    ):
        raise ValueError("invalid abstain phrases")
    return config


@lru_cache(maxsize=1024)
def _normalized_phrase(phrase: str) -> str:
    return normalize_text(phrase)


def _matches(text: str, phrase: str) -> list[tuple[int, int]]:
    phrase = _normalized_phrase(phrase)
    if not phrase:
        return []
    return [
        match.span()
        for match in re.finditer(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text)
    ]


def _source_values(record: dict, field: str) -> list[str]:
    structured = record.get("source_classifications") or {}
    values = structured.get(field)
    if values is None:
        values = (record.get("source_" + field) or "").split("|")
    if isinstance(values, str):
        values = [values]
    return [str(value).strip() for value in values if value]


class WeakSupervisor:
    def __init__(self, config: dict[str, Any] | None = None):
        self.config = config if config is not None else load_config()
        self.config_hash = hashlib.sha256(
            json.dumps(self.config, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        taxonomy = load_taxonomy()
        self.keywords = list(self.config["keyword_rules"])
        if self.config["use_taxonomy_phrases"]:
            self.keywords.extend(
                {
                    "id": "taxonomy:" + node["id"],
                    "scope_id": node["id"],
                    "phrases": scope_terms(node),
                }
                for node in taxonomy["scopes"]
                if node["id"] != "other.unknown" and scope_terms(node)
            )

    def label(self, record: dict[str, Any]) -> dict[str, Any]:
        # Never silently mix a reviewed annotation with a weak prediction.
        if any(
            key in record
            for key in (
                "annotation_status",
                "annotation_id",
                "reviewer_id",
                "adjudication_id",
                "gold_label",
                "gold_labels",
                "primary_scope",
                "scope_id",
                "weak_label",
            )
        ):
            raise ValueError(
                "weak labeling requires canonical records without annotation or prior weak labels"
            )
        normalized = normalize_with_offsets(
            record.get("original_description")
            or record.get("description")
            or record.get("processed_description")
        )
        text = normalized["text"]
        votes: list[dict] = []
        abstentions: list[dict] = []
        for phrase in self.config["abstain_phrases"]:
            if _matches(text, phrase):
                abstentions.append({"rule_id": "abstain_phrase", "evidence": phrase})
        if not abstentions:
            # Suppress a shorter phrase when it is contained in a longer match,
            # e.g. "remodel" inside "kitchen remodel".
            hits = []
            for rule in self.keywords:
                for phrase in rule["phrases"]:
                    for start, end in _matches(text, phrase):
                        hits.append((start, end, rule, phrase))
            for start, end, rule, phrase in hits:
                if any(
                    a <= start and end <= b and (a < start or end < b)
                    for a, b, _, _ in hits
                ):
                    continue
                span = original_span(normalized["offsets"], start, end)
                if is_negated(span, normalized["negations"]):
                    abstentions.append({"rule_id": rule["id"], "evidence": phrase, "reason": "negated"})
                    continue
                vote = {
                    "rule_id": rule["id"],
                    "kind": "keyword",
                    "scope_id": rule["scope_id"],
                    "evidence": phrase,
                    "start_char": span[0],
                    "end_char": span[1],
                }
                if vote not in votes:
                    votes.append(vote)
            for rule in self.config["crosswalks"]:
                if normalized["negations"]:
                    continue
                if record.get("municipality_id") != rule["municipality_id"]:
                    continue
                allowed = {normalize_text(value) for value in rule["values"]}
                for value in _source_values(record, rule["field"]):
                    if normalize_text(value) in allowed:
                        vote = {
                            "rule_id": rule["id"],
                            "kind": "crosswalk",
                            "scope_id": rule["scope_id"],
                            "field": rule["field"],
                            "evidence": value,
                        }
                        if vote not in votes:
                            votes.append(vote)
        scopes = sorted({vote["scope_id"] for vote in votes})
        status = "conflict" if len(scopes) > 1 else "labeled" if scopes else "abstained"
        return {
            "status": status,
            "scope_id": scopes[0] if len(scopes) == 1 else None,
            "review_status": "unreviewed_weak",
            "config_version": self.config["version"],
            "config_sha256": self.config_hash,
            "taxonomy_version": self.config["taxonomy_version"],
            "votes": votes,
            "abstentions": abstentions,
        }


def label_records(records: list[dict], supervisor: WeakSupervisor) -> list[dict]:
    return [{**record, "weak_label": supervisor.label(record)} for record in records]


def labeling_report(records: list[dict], gold: list[dict] | None = None) -> dict:
    """Measure coverage and agreement against separately supplied human labels."""
    counts = Counter(row["weak_label"]["status"] for row in records)
    n = len(records)
    by_scope = Counter(
        row["weak_label"]["scope_id"]
        for row in records
        if row["weak_label"]["status"] == "labeled"
    )
    by_rule: dict[str, Counter] = {}
    for row in records:
        weak = row["weak_label"]
        for rule_id in {vote["rule_id"] for vote in weak["votes"]}:
            by_rule.setdefault(rule_id, Counter())[weak["status"]] += 1
    report = {
        "records": n,
        "labeled": counts["labeled"],
        "conflicts": counts["conflict"],
        "abstained": counts["abstained"],
        "coverage": counts["labeled"] / n if n else 0.0,
        "scope_counts": dict(sorted(by_scope.items())),
        "rule_outcomes": {
            key: dict(sorted(value.items())) for key, value in sorted(by_rule.items())
        },
        "human_evaluation": None,
    }
    if gold is None:
        return report
    indexed = {}
    for row in gold:
        if row.get("annotation_status") not in {
            "approved",
            "adjudicated",
        } or not row.get("reviewer_id"):
            raise ValueError(
                "gold evaluation requires approved or adjudicated human annotations with reviewer_id"
            )
        if "weak_label" in row:
            raise ValueError("weak labels cannot be used as gold")
        scope = row.get("scope_id") or row.get("primary_scope")
        record_id = row.get("record_id")
        if not record_id or not isinstance(scope, str) or record_id in indexed:
            raise ValueError("gold records need unique record_id and a scope")
        indexed[record_id] = scope
    ids = [row.get("record_id") for row in records]
    if any(not record_id for record_id in ids) or len(ids) != len(set(ids)):
        raise ValueError("evaluation records need unique record_id")
    pairs = [
        (row["weak_label"], indexed[row["record_id"]])
        for row in records
        if row["record_id"] in indexed
    ]
    emitted = [
        (weak["scope_id"], truth)
        for weak, truth in pairs
        if weak["status"] == "labeled"
    ]
    correct = sum(pred == truth for pred, truth in emitted)
    labels = sorted({truth for _, truth in pairs} | {pred for pred, _ in emitted})
    metrics = {}
    for label in labels:
        tp = sum(pred == label and truth == label for pred, truth in emitted)
        fp = sum(pred == label and truth != label for pred, truth in emitted)
        fn = sum(truth == label and weak["scope_id"] != label for weak, truth in pairs)
        metrics[label] = {
            "support": sum(truth == label for _, truth in pairs),
            "precision": tp / (tp + fp) if tp + fp else 0.0,
            "recall": tp / (tp + fn) if tp + fn else 0.0,
        }
    rule_quality: dict[str, Counter] = {}
    for weak, truth in pairs:
        for rule_id, scope in {
            (vote["rule_id"], vote["scope_id"]) for vote in weak["votes"]
        }:
            counts_for_rule = rule_quality.setdefault(rule_id, Counter())
            counts_for_rule["correct" if scope == truth else "incorrect"] += 1
    report["human_evaluation"] = {
        "matched": len(pairs),
        "unmatched_gold": len(indexed) - len(pairs),
        "labeled": len(emitted),
        "coverage": len(emitted) / len(pairs) if pairs else 0.0,
        "accuracy_when_labeled": correct / len(emitted) if emitted else None,
        "per_scope": metrics,
        "per_rule": {
            rule: {
                "votes": count["correct"] + count["incorrect"],
                "precision": count["correct"] / (count["correct"] + count["incorrect"]),
            }
            for rule, count in sorted(rule_quality.items())
        },
    }
    return report
