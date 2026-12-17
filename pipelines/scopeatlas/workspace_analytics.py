"""Summaries of locally available permits for the workspace dashboard."""

import sqlite3
from collections import Counter
from functools import lru_cache
from math import isfinite
from pathlib import Path

from .core import classify_rules, load_taxonomy
from .ingest import sources

LIMIT = 5000


def _coordinate(value, bound):
    try:
        number = float(value)
        return number if isfinite(number) and abs(number) <= bound else None
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=8)
def summarize(records_json, source_id, taxonomy_version):
    # The caller supplies a content key so cached summaries expire when files change.
    import json

    records = json.loads(records_json)
    selected = [r for r in records if not source_id or r.get("source_id") == source_id]
    selected.sort(key=lambda r: str(r.get("record_id", "")))
    taxonomy = load_taxonomy()
    cities, scopes, links, confidence = {}, Counter(), Counter(), Counter()
    classified = unfamiliar = 0
    described = sum(
        bool(
            r.get("processed_description")
            or r.get("original_description")
            or r.get("description")
        )
        for r in selected
    )
    for row in selected[:LIMIT]:
        city = str(row.get("municipality_id") or "unknown")
        entry = cities.setdefault(city, {"id": city, "count": 0, "coordinates": []})
        entry["count"] += 1
        lat, lon = (
            _coordinate(row.get("latitude"), 90),
            _coordinate(row.get("longitude"), 180),
        )
        if lat is not None and lon is not None:
            entry["coordinates"].append([lon, lat])
        description = (
            row.get("processed_description")
            or row.get("original_description")
            or row.get("description")
            or ""
        )
        if not description:
            continue
        result = classify_rules(description, taxonomy)
        scope = result["primary_scope"]["scope_id"]
        if not result["abstained"]:
            classified += 1
        else:
            unfamiliar += 1
        scopes[scope] += 1
        links[city, scope] += 1
        score = result["confidence_score"]
        confidence[f"{min(9, int(score * 10)) / 10:.1f}"] += 1
    for entry in cities.values():
        coords = entry.pop("coordinates")
        entry["coordinates"] = (
            [sum(c[i] for c in coords) / len(coords) for i in (0, 1)]
            if coords
            else None
        )
    labels = {s["id"]: s["label"] for s in taxonomy["scopes"]}
    return {
        "total": len(selected),
        "described": described,
        "analyzed": min(len(selected), LIMIT),
        "limit": LIMIT,
        "classified": classified,
        "unfamiliar": unfamiliar,
        "taxonomy_count": len(
            [s for s in taxonomy["scopes"] if s.get("status", "active") == "active"]
        ),
        "taxonomy_version": taxonomy_version,
        "municipalities": sorted(cities.values(), key=lambda c: c["id"]),
        "scopes": [
            {"id": key, "label": labels.get(key, key), "count": count}
            for key, count in scopes.most_common()
        ],
        "links": [
            {"city": city, "scope": scope, "count": count}
            for (city, scope), count in sorted(links.items())
        ],
        "confidence": [
            {"bucket": f"{i / 10:.1f}", "count": confidence[f"{i / 10:.1f}"]}
            for i in range(10)
        ],
    }


def review_activity(path: Path):
    if not path.is_file():
        return []
    try:
        with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as db:
            rows = db.execute(
                "SELECT substr(created_at,1,10), count(*) FROM annotation_history WHERE annotation_status='approved' GROUP BY 1 ORDER BY 1 DESC LIMIT 30"
            ).fetchall()
            return [{"date": day, "count": count} for day, count in reversed(rows)]
    except sqlite3.Error:
        return []


def source_options():
    return [{"id": s["id"], "city": s["city"], "url": s["url"]} for s in sources()]


def supports_model(active):
    from .training import FAMILIES

    manifest = active["manifest"]
    supported = (
        manifest["model_id"] != "rules"
        and manifest["model_family"] in FAMILIES
        and Path(active["artifact_path"]).suffix == ".joblib"
    )
    if not supported:
        return False
    try:
        _load_bundle(active["artifact_path"], manifest["artifact_checksum"])
    except (ValueError, OSError, ImportError, EOFError):
        return False
    return True


@lru_cache(maxsize=2)
def _load_bundle(path, checksum):
    import joblib

    from .training import TrainingBundle

    bundle = joblib.load(path)
    if not isinstance(bundle, TrainingBundle) or "scope" not in bundle.tasks:
        raise ValueError("Active artifact must be a scope training bundle")
    return bundle


def predict_registered(active, description):
    if not supports_model(active):
        raise ValueError("Active model does not support workspace classification")
    manifest = active["manifest"]
    bundle = _load_bundle(active["artifact_path"], manifest["artifact_checksum"])
    prediction = bundle.predict([description])[0]
    taxonomy = load_taxonomy()
    labels = {scope["id"]: scope["label"] for scope in taxonomy["scopes"]}
    primary = prediction["primary_scope"]
    result = classify_rules(description, taxonomy)
    result.update(
        {
            "primary_scope": {
                "scope_id": primary,
                "label": labels.get(primary, primary),
                "matched_terms": [],
            },
            "secondary_scopes": [
                {"scope_id": s, "label": labels.get(s, s), "matched_terms": []}
                for s in prediction["secondary_scopes"]
            ],
            "construction_lifecycle": prediction["predictions"].get(
                "lifecycle", "unknown"
            ),
            "confidence_score": max(prediction["scores"]["scope"].values()),
            "abstained": False,
            "review_status": "unreviewed_prediction",
            "method": "registered_model",
            "model_id": manifest["model_id"],
            "prediction": prediction["predictions"],
            "lifecycle_scope_conflict": prediction.get("lifecycle_scope_conflict"),
        }
    )
    return result
