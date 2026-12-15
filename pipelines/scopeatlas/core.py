from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from .preprocessing import (
    is_negated,
    normalize_text,
    normalize_with_offsets,
    original_span,
)

ROOT = Path(__file__).resolve().parents[2]
TAXONOMY_PATH = ROOT / "taxonomy/versions/1.0.0.json"
SOURCES_PATH = ROOT / "datasets/manifests/sources.json"


def load_taxonomy(path: Path = TAXONOMY_PATH) -> dict[str, Any]:
    data = json.loads(path.read_text())
    ids = [x["id"] for x in data["scopes"]]
    if len(ids) != len(set(ids)) or "other.unknown" not in ids:
        raise ValueError("taxonomy IDs must be unique and include other.unknown")
    for node in data["scopes"]:
        if not node.get("label") or not node.get("lifecycle"):
            raise ValueError(f"incomplete taxonomy node: {node.get('id')}")
    return data


_PII = [
    (
        re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
        "[REDACTED_EMAIL]",
    ),
    (
        re.compile(
            r"(?<!\w)(?:\+?1[ .-]?)?(?:\(?\d{3}\)?[ .-]?)\d{3}[ .-]?\d{4}(?!\w)"
        ),
        "[REDACTED_PHONE]",
    ),
]


def redact_incidental_pii(text: str | None) -> str:
    value = text or ""
    for pattern, replacement in _PII:
        value = pattern.sub(replacement, value)
    return value


def extract_entities(text: str) -> list[dict[str, Any]]:
    """Return conservative, span-aligned candidates; these are not reviewed facts."""
    value = text or ""
    patterns: list[tuple[str, re.Pattern[str]]] = [
        ("area", re.compile(r"\b\d[\d,]*(?:\.\d+)?\s*(?:sq\.?\s*ft\.?|sqft|square feet|square foot|sf|m²|sqm|square meters?)\b", re.IGNORECASE)),
        ("power", re.compile(r"\b\d[\d,]*(?:\.\d+)?\s*(?:kw|kilowatts?|w|watts?)\b", re.IGNORECASE)),
        ("current", re.compile(r"\b\d[\d,]*(?:\.\d+)?\s*(?:amps?|amperes?|a)\b", re.IGNORECASE)),
        ("money", re.compile(r"\$\s?\d[\d,]*(?:\.\d{1,2})?\b", re.IGNORECASE)),
        ("quantity", re.compile(r"\b\d[\d,]*(?:\.\d+)?\s+(?:windows?|doors?|fixtures?|units?|stories|floors?|bathrooms?|bedrooms?|outlets?|panels?)\b", re.IGNORECASE)),
        ("length", re.compile(r"\b\d[\d,]*(?:\.\d+)?\s*(?:linear\s+feet|feet|foot|ft\.?|inches|inch|in\.?|millimeters?|mm|centimeters?|cm|meters?|metres?|m)\b", re.IGNORECASE)),
    ]
    entities: list[dict[str, Any]] = []
    occupied: list[tuple[int, int]] = []
    for kind, pattern in patterns:
        for match in pattern.finditer(value):
            start, end = match.span()
            # Prefer the more specific area/power/current match over generic length.
            if kind == "length" and any(a <= start and end <= b for a, b in occupied):
                continue
            raw = match.group(0)
            number_match = re.search(r"\d[\d,]*(?:\.\d+)?", raw)
            if not number_match:
                continue
            number = float(number_match.group(0).replace(",", ""))
            unit_text = raw[number_match.end():].strip().lower().rstrip(".")
            normalized_value: float | None = number
            normalized_unit = unit_text
            if kind == "area":
                if unit_text in {"sf", "sq ft", "sq. ft", "sqft", "square feet", "square foot"}:
                    normalized_value, normalized_unit = round(number * 0.09290304, 6), "m²"
                else:
                    normalized_unit = "m²"
            elif kind == "length":
                if unit_text in {"ft", "ft.", "feet", "foot", "linear feet"}:
                    normalized_value, normalized_unit = round(number * 0.3048, 6), "m"
                elif unit_text in {"in", "in.", "inch", "inches"}:
                    normalized_value, normalized_unit = round(number * 0.0254, 6), "m"
                elif unit_text == "cm" or unit_text.startswith(("centimeter", "centimetre")):
                    normalized_value, normalized_unit = round(number / 100, 6), "m"
                elif unit_text == "mm" or unit_text.startswith("millimeter"):
                    normalized_value, normalized_unit = round(number / 1000, 6), "m"
                else:
                    normalized_unit = "m"
            elif kind == "power":
                if unit_text in {"w", "watt", "watts"}:
                    normalized_value = round(number / 1000, 6)
                normalized_unit = "kW"
            elif kind == "current":
                normalized_unit = "A"
            elif kind == "money":
                normalized_unit = "USD"
            elif kind == "quantity":
                normalized_unit = re.sub(r"s$", "", unit_text)

            context = value[max(0, start - 60):start].lower()
            clause_context = re.split(r"[,;.!?]", context)[-1]
            negated = bool(re.search(r"\b(?:no\s+(?:work\s+on\s+)?|not\s+|without\s+|exclude\s+|excluding\s+|remove\s+)(?:any\s+)?(?:new\s+|existing\s+)?$", clause_context))
            existing = bool(re.search(r"\bexisting\s+$", context))
            uncertain = bool(re.search(r"\b(?:possible|possibly|approx(?:imately)?|about|roughly|unknown)\s+$", context))
            entities.append({
                "type": kind,
                "text": raw,
                "start_char": start,
                "end_char": end,
                "parsed_value": number,
                "original_unit": unit_text or None,
                "normalized_value": normalized_value,
                "normalized_unit": normalized_unit,
                "extraction_method": "regex_candidate",
                "status": "candidate_unreviewed",
                "negated": negated,
                "condition": "existing" if existing else "proposed",
                "uncertain": uncertain,
            })
            occupied.append((start, end))
    return sorted(entities, key=lambda e: (e["start_char"], e["end_char"], e["type"]))


@lru_cache(maxsize=1024)
def _normalized_term(term: str) -> str:
    return normalize_text(term)


def classify_rules(description: str, taxonomy: dict | None = None) -> dict[str, Any]:
    taxonomy = taxonomy or load_taxonomy()
    normalized = normalize_with_offsets(description)
    clean = normalized["text"]
    candidates = []
    evidence_spans = []
    for node in taxonomy["scopes"]:
        matches = []
        for term in node["terms"]:
            phrase = _normalized_term(term)
            if not phrase:
                continue
            for match in re.finditer(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", clean):
                span = original_span(normalized["offsets"], *match.span())
                negated = is_negated(span, normalized["negations"])
                evidence_spans.append({
                    "scope_id": node["id"], "term": term,
                    "start_char": span[0], "end_char": span[1], "negated": negated,
                })
                if not negated and term not in matches:
                    matches.append(term)
        if matches:
            candidates.append((node, max(len(x) for x in matches), matches))
    candidates.sort(key=lambda item: (-item[1], item[0]["id"]))
    selected = []
    seen_lifecycle = set()
    for node, _, matches in candidates:
        if node["id"] not in [item["scope_id"] for item in selected]:
            selected.append(
                {
                    "scope_id": node["id"],
                    "label": node["label"],
                    "matched_terms": matches,
                }
            )
        seen_lifecycle.add(node["lifecycle"])
    if not selected:
        selected = [
            {
                "scope_id": "other.unknown",
                "label": "Unknown or insufficient detail",
                "matched_terms": [],
            }
        ]
    signals = sorted({m for item in selected for m in item["matched_terms"]})
    # This intentionally is a transparent weak-label rule baseline, not a trained model.
    score = (
        min(0.94, 0.42 + 0.12 * len(signals) + 0.025 * len(selected))
        if signals
        else 0.0
    )
    abstain = not signals or len(seen_lifecycle) > 1 or len(clean) < 4
    return {
        "primary_scope": selected[0],
        "secondary_scopes": selected[1:],
        "construction_lifecycle": next(iter(seen_lifecycle))
        if len(seen_lifecycle) == 1
        else ("mixed" if seen_lifecycle else "unknown"),
        "confidence_score": round(score, 3),
        "novelty_score": 1.0 if not signals else round(max(0, 1 - score), 3),
        "abstained": abstain,
        "review_status": "unreviewed_heuristic",
        "method": "deterministic_weak_label_rules",
        "taxonomy_version": taxonomy["taxonomy_version"],
        "extracted_entities": extract_entities(description),
        "evidence_terms": signals,
        "evidence_spans": evidence_spans,
        "scope_segments": normalized["segments"],
    }


def record_id(source_id: str, source_record_id: str) -> str:
    return hashlib.sha256(f"{source_id}:{source_record_id}".encode()).hexdigest()[:24]


def city_held_out_folds(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Create city folds and remove known duplicate/project-linked training rows."""
    cities = sorted({str(row.get("municipality_id") or "unknown") for row in records})

    def duplicate_key(row: dict[str, Any]) -> str | None:
        description = normalize_text(
            row.get("processed_description")
            or row.get("original_description")
            or row.get("description")
            or ""
        )
        return hashlib.sha256(description.encode()).hexdigest() if description else None

    folds = []
    for city in cities:
        test = [row for row in records if str(row.get("municipality_id") or "unknown") == city]
        test_ids = {row["record_id"] for row in test}
        heldout_text = {key for row in test if (key := duplicate_key(row))}
        heldout_projects = {
            (str(row.get("municipality_id") or "unknown"), str(row["project_group_id"]))
            for row in test
            if row.get("project_group_id")
        }
        train, excluded = [], []
        for row in records:
            if row["record_id"] in test_ids:
                continue
            key = duplicate_key(row)
            project_key = (
                str(row.get("municipality_id") or "unknown"),
                str(row.get("project_group_id")),
            ) if row.get("project_group_id") else None
            if (key and key in heldout_text) or (project_key and project_key in heldout_projects):
                excluded.append(row["record_id"])
            else:
                train.append(row["record_id"])
        folds.append({
            "held_out_municipality": city,
            "train_record_ids": train,
            "test_record_ids": [row["record_id"] for row in test],
            "excluded_overlap_record_ids": excluded,
        })
    return folds


def canonicalize(row: dict, source: dict, ingested_at: str | None = None) -> dict:
    source_id = source["id"]
    source_record_id = str(row.get(source["id_field"]) or "")
    desc_fields = source["description_fields"]
    original = " ".join(
        str(row.get(k) or "").strip() for k in desc_fields if row.get(k)
    )
    normalized = normalize_with_offsets(original)
    processed = normalized["text"]
    permit_types = [
        str(row[k]).strip()
        for k in source.get("permit_type_fields", source.get("type_fields", []))
        if row.get(k)
    ]
    work_types = [
        str(row[k]).strip() for k in source.get("work_type_fields", []) if row.get(k)
    ]
    lat = row.get(source.get("latitude_field", "latitude")) or row.get("latitude")
    lon = row.get(source.get("longitude_field", "longitude")) or row.get("longitude")
    return {
        "record_id": record_id(source_id, source_record_id),
        "source_id": source_id,
        "source_record_id": source_record_id,
        "municipality_id": source["municipality_id"],
        "source_url": source["url"],
        "record_granularity": source["record_granularity"],
        "source_permit_type": " | ".join(permit_types),
        "source_work_type": " | ".join(work_types),
        "original_description": original,
        "processed_description": processed,
        "normalization": {key: value for key, value in normalized.items() if key != "text"},
        "issued_date": row.get(source.get("date_field", "")),
        "project_group_id": None,
        "building_use": "unknown",
        "latitude": lat,
        "longitude": lon,
        "source_updated_at": row.get(source.get("updated_field", "")),
        "ingested_at": ingested_at or datetime.now(UTC).isoformat(),
        "content_hash": hashlib.sha256(
            json.dumps(row, sort_keys=True, default=str).encode()
        ).hexdigest(),
        "dataset_version": "unversioned-ingest",
        "source_classifications": {
            "permit_type": permit_types,
            "work_type": work_types,
        },
    }
