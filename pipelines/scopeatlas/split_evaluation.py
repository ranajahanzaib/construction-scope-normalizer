"""Evaluate fixed split manifests with fold-local feature fitting."""

from __future__ import annotations

import math
from collections import defaultdict

import numpy as np
from scipy.sparse import csr_matrix, hstack
from sklearn.feature_extraction import DictVectorizer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score

from .core import extract_entities, load_taxonomy
from .splits import FEATURE_SETS, build_manifest, fingerprint


def _description(row):
    return (
        row.get("description")
        or row.get("processed_description")
        or row.get("original_description")
        or ""
    )


def _features(row, mode):
    if mode == "entities":
        counts = defaultdict(float)
        for entity in extract_entities(_description(row)):
            if not entity.get("negated"):
                counts[entity["type"]] += 1
        return dict(counts)
    if mode == "municipal":
        return {"municipality": str(row.get("municipality_id") or "unknown")}
    if mode == "source_categories":
        return {
            key: str(row.get(key) or "unknown")
            for key in ("source_permit_type", "source_work_type")
        }
    return {}


def _matrix(train, test, mode):
    if mode == "semantic":

        def embeddings(rows):
            result = np.asarray(
                [r.get("semantic_embedding") for r in rows], dtype=float
            )
            if result.ndim != 2 or not result.shape[1] or not np.isfinite(result).all():
                raise ValueError(
                    "Finite, equally sized semantic_embedding vectors are required"
                )
            return csr_matrix(result)

        x_train, x_test = embeddings(train), embeddings(test)
        if x_train.shape[1] != x_test.shape[1]:
            raise ValueError("Training and test embedding dimensions differ")
        return x_train, x_test
    text = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
    x_train = text.fit_transform([_description(r) for r in train])
    x_test = text.transform([_description(r) for r in test])
    if mode != "description":
        extra = DictVectorizer()
        e_train = extra.fit_transform([_features(r, mode) for r in train])
        e_test = extra.transform([_features(r, mode) for r in test])
        x_train, x_test = hstack([x_train, e_train]), hstack([x_test, e_test])
    return x_train, x_test


def evaluate_manifest(
    records, manifest, feature_sets=FEATURE_SETS, embedding_model=None
):
    """Evaluate approved single-scope labels without fitting features on test rows."""
    if (
        manifest.get("schema_version") != 1
        or fingerprint(records) != manifest["dataset_sha256"]
    ):
        raise ValueError("Manifest does not match the dataset")
    params = manifest["parameters"]
    expected = build_manifest(
        records,
        manifest["method"],
        manifest["seed"],
        test_fraction=params["test_fraction"],
        cutoff=params["cutoff"],
        seeds=params["sampling_seeds"] if manifest["method"] == "adaptation" else None,
        budgets=params["budgets"] if manifest["method"] == "adaptation" else None,
    )
    if manifest != expected:
        raise ValueError("Manifest differs from the reproducible split definition")
    if not feature_sets or any(mode not in FEATURE_SETS for mode in feature_sets):
        raise ValueError("Unknown or empty feature sets")
    version = load_taxonomy()["taxonomy_version"]
    if any(
        r.get("annotation_status") != "approved"
        or not r.get("scope_id")
        or "weak_label" in r
        or r.get("taxonomy_version", version) != version
        for r in records
    ):
        raise ValueError(
            "Evaluation requires approved human labels in the current taxonomy"
        )
    by_id = {r["record_id"]: r for r in records}
    groups = manifest["leakage_groups"]
    reports = []
    for fold in manifest["folds"]:
        for mode in feature_sets:
            info = {
                k: fold[k]
                for k in ("held_out_municipality", "sampling_seed", "adaptation_budget")
                if k in fold
            }
            info["features"] = mode
            if fold.get("unavailable"):
                reports.append(
                    {**info, "status": "unavailable", "reason": fold["unavailable"]}
                )
                continue
            train_ids, test_ids = fold["train_record_ids"], fold["test_record_ids"]
            if set(train_ids) & set(test_ids):
                raise ValueError("Train and test records overlap")
            if manifest["method"] != "random" and {groups[i] for i in train_ids} & {
                groups[i] for i in test_ids
            }:
                raise ValueError("Train and test leakage groups overlap")
            train, test = [by_id[i] for i in train_ids], [by_id[i] for i in test_ids]
            info.update(train_n=len(train), test_n=len(test))
            if not test or len({r["scope_id"] for r in train}) < 2:
                reports.append(
                    {
                        **info,
                        "status": "unavailable",
                        "reason": "Insufficient training classes or test rows",
                    }
                )
                continue
            if mode == "semantic" and not embedding_model:
                reports.append(
                    {
                        **info,
                        "status": "unavailable",
                        "reason": "Frozen embedding model provenance required",
                    }
                )
                continue
            try:
                x_train, x_test = _matrix(train, test, mode)
            except (ValueError, TypeError) as exc:
                reports.append({**info, "status": "unavailable", "reason": str(exc)})
                continue
            classifier = LogisticRegression(
                max_iter=1000, class_weight="balanced", random_state=manifest["seed"]
            )
            classifier.fit(x_train, [r["scope_id"] for r in train])
            predictions = classifier.predict(x_test)
            truth = [r["scope_id"] for r in test]
            reports.append(
                {
                    **info,
                    "status": "evaluated",
                    "accuracy": float(accuracy_score(truth, predictions)),
                    "macro_f1": float(
                        f1_score(truth, predictions, average="macro", zero_division=0)
                    ),
                }
            )
    aggregates = defaultdict(list)
    for report in reports:
        if report["status"] == "evaluated" and "sampling_seed" in report:
            aggregates[
                (
                    report["held_out_municipality"],
                    report["adaptation_budget"],
                    report["features"],
                )
            ].append(report["macro_f1"])
    curves = []
    for (city, budget, mode), scores in sorted(aggregates.items()):
        mean = sum(scores) / len(scores)
        curves.append(
            {
                "held_out_municipality": city,
                "adaptation_budget": budget,
                "features": mode,
                "runs": len(scores),
                "macro_f1_mean": mean,
                "macro_f1_std": math.sqrt(
                    sum((s - mean) ** 2 for s in scores) / len(scores)
                ),
            }
        )
    return {
        "dataset_sha256": manifest["dataset_sha256"],
        "method": manifest["method"],
        "embedding_model": embedding_model,
        "folds": reports,
        "learning_curves": curves,
        "primary_features": "description",
        "secondary_features": "municipal uses target municipality IDs; source_categories uses target permit/work categories; semantic uses supplied frozen embeddings",
    }
