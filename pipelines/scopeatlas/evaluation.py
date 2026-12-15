"""Calibration, novelty signals and abstention for fixed model predictions."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.special import softmax
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics.pairwise import cosine_similarity

from .evaluation_metrics import (
    calibration_metrics,
    classification_metrics,
    entity_metrics,
    grouped_bootstrap,
    novelty_metrics,
)
from .splits import leakage_groups
from .taxonomy_schema import CURRENT_VERSION


def labels(row):
    value = row.get("true_labels")
    if value is None:
        value = [row["scope_id"]] if row.get("scope_id") else []
    if not isinstance(value, list) or not all(isinstance(x, str) and x for x in value):
        raise ValueError("true_labels must be a list of nonempty strings")
    if len(set(value)) != len(value):
        raise ValueError("Duplicate true labels")
    return value


def probability_matrix(rows, classes, field="probabilities"):
    result = []
    for row in rows:
        values = row.get(field)
        if not isinstance(values, dict) or set(values) != set(classes):
            raise ValueError(f"{field} must contain exactly the training classes")
        result.append([values[c] for c in classes])
    p = np.asarray(result, dtype=float).reshape(len(rows), len(classes))
    if (
        not np.isfinite(p).all()
        or (p < 0).any()
        or not np.allclose(p.sum(axis=1), 1, atol=1e-6)
    ):
        raise ValueError(
            f"{field} must contain finite nonnegative probabilities summing to one"
        )
    return p


class Calibrator:
    def __init__(self, method="temperature"):
        if method not in ("none", "temperature", "sigmoid", "isotonic"):
            raise ValueError("Unknown calibration method")
        self.method = method
        self.models = []
        self.temperature = 1.0

    def fit(self, probabilities, targets):
        p = np.asarray(probabilities, dtype=float)
        y = np.asarray(targets, dtype=int)
        if self.method == "none":
            return self
        if len(y) < 2 or p.ndim != 2 or len(p) != len(y):
            raise ValueError(
                "Calibration requires aligned validation probabilities and labels"
            )
        if self.method == "temperature":

            def loss(log_temperature):
                q = softmax(
                    np.log(np.clip(p, 1e-15, 1)) / math.exp(log_temperature), axis=1
                )
                return -np.log(np.clip(q[np.arange(len(y)), y], 1e-15, 1)).mean()

            result = minimize_scalar(loss, bounds=(-5, 5), method="bounded")
            if not result.success:
                raise ValueError("Temperature optimization failed")
            self.temperature = math.exp(result.x)
        else:
            self.models = []
            for i in range(p.shape[1]):
                binary = (y == i).astype(int)
                if len(set(binary)) < 2:
                    raise ValueError(
                        "Calibration needs positive and negative validation examples for each class"
                    )
                if self.method == "sigmoid":
                    model = LogisticRegression(C=1e6, max_iter=1000)
                    model.fit(self._logit(p[:, i]).reshape(-1, 1), binary)
                else:
                    model = IsotonicRegression(out_of_bounds="clip")
                    model.fit(p[:, i], binary)
                self.models.append(model)
        return self

    @staticmethod
    def _logit(p):
        p = np.clip(p, 1e-12, 1 - 1e-12)
        return np.log(p / (1 - p))

    def transform(self, probabilities):
        p = np.asarray(probabilities, dtype=float)
        if self.method == "none":
            return p.copy()
        if self.method == "temperature":
            return softmax(np.log(np.clip(p, 1e-15, 1)) / self.temperature, axis=1)
        if not self.models:
            raise ValueError("Calibrator has not been fitted")
        if self.method == "sigmoid":
            q = np.column_stack(
                [
                    model.predict_proba(self._logit(p[:, i]).reshape(-1, 1))[:, 1]
                    for i, model in enumerate(self.models)
                ]
            )
        else:
            q = np.column_stack(
                [model.predict(p[:, i]) for i, model in enumerate(self.models)]
            )
        sums = q.sum(axis=1, keepdims=True)
        return np.divide(q, sums, out=np.full_like(q, 1 / q.shape[1]), where=sums > 0)


def _tokens(text):
    return re.findall(r"\b[a-z][a-z0-9_-]*\b", (text or "").lower())


def _embeddings(rows):
    try:
        x = np.asarray([r["embedding"] for r in rows], dtype=float)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Finite, equally sized embeddings are required") from exc
    if (
        x.ndim != 2
        or not x.shape[1]
        or not np.isfinite(x).all()
        or (np.linalg.norm(x, axis=1) == 0).any()
    ):
        raise ValueError("Finite nonzero embeddings are required")
    return x


class NoveltyDetector:
    def fit(self, train, classes):
        self.classes = list(classes)
        self.vocabulary = Counter(
            token for row in train for token in _tokens(row.get("text"))
        )
        self.embeddings = self.centroids = None
        if train and all("embedding" in r for r in train):
            self.embeddings = _embeddings(train)
            self.centroids = np.asarray(
                [
                    self.embeddings[[c in labels(r) for r in train]].mean(axis=0)
                    for c in classes
                ]
            )
            if (
                not np.isfinite(self.centroids).all()
                or (np.linalg.norm(self.centroids, axis=1) == 0).any()
            ):
                self.centroids = None
        return self

    def score(self, row, probabilities):
        p = np.asarray(probabilities, dtype=float)
        entropy = float(-np.sum(p * np.log(np.clip(p, 1e-15, 1))) / math.log(len(p)))
        top = np.sort(p)
        tokens = _tokens(row.get("text"))
        unsupported = (
            sum(token not in self.vocabulary for token in tokens) / len(tokens)
            if tokens
            else None
        )
        scores = {
            "entropy": entropy,
            "margin_uncertainty": float(1 - (top[-1] - top[-2])),
            "unsupported_terms": unsupported,
            "centroid_distance": None,
            "nearest_distance": None,
            "ensemble_disagreement": None,
        }
        if self.embeddings is not None and "embedding" in row:
            x = _embeddings([row])
            if x.shape[1] != self.embeddings.shape[1]:
                raise ValueError("Query and training embedding dimensions differ")
            scores["nearest_distance"] = float(
                1 - np.max(cosine_similarity(x, self.embeddings))
            )
            if self.centroids is not None:
                scores["centroid_distance"] = float(
                    1 - np.max(cosine_similarity(x, self.centroids))
                )
        members = row.get("ensemble_probabilities")
        if members is not None:
            if not isinstance(members, list) or not members:
                raise ValueError("ensemble_probabilities must be a nonempty list")
            votes = probability_matrix(
                [{"probabilities": x} for x in members], self.classes
            ).argmax(axis=1)
            scores["ensemble_disagreement"] = float(
                1 - np.bincount(votes, minlength=len(self.classes)).max() / len(votes)
            )
        return scores


@dataclass(frozen=True)
class AbstentionPolicy:
    min_tokens: int = 3
    confidence: float = 0.8
    ambiguity_margin: float = 0.15
    unfamiliar_terms: float = 0.7
    embedding_distance: float = 0.5
    nearest_distance: float = 0.7
    entropy: float = 0.9
    disagreement: float = 0.5

    def __post_init__(self):
        if (
            not isinstance(self.min_tokens, int)
            or self.min_tokens < 1
            or any(
                not 0 <= x <= 1
                for x in (
                    self.confidence,
                    self.ambiguity_margin,
                    self.unfamiliar_terms,
                    self.disagreement,
                    self.entropy,
                )
            )
            or not 0 <= self.embedding_distance <= 2
            or not 0 <= self.nearest_distance <= 2
        ):
            raise ValueError("Invalid abstention thresholds")

    def decide(self, row, probabilities, scores):
        p = np.sort(probabilities)
        if len(_tokens(row.get("text"))) < self.min_tokens:
            return "insufficient_description"
        if row.get("conflicting_evidence") or (
            scores["ensemble_disagreement"] is not None
            and scores["ensemble_disagreement"] >= self.disagreement
        ):
            return "conflicting_evidence"
        if (
            scores["centroid_distance"] is not None
            and scores["centroid_distance"] >= self.embedding_distance
        ):
            return "possible_out_of_taxonomy"
        if (
            scores.get("nearest_distance") is not None
            and scores["nearest_distance"] >= self.nearest_distance
        ):
            return "possible_out_of_taxonomy"
        if (
            scores["unsupported_terms"] is not None
            and scores["unsupported_terms"] >= self.unfamiliar_terms
        ):
            return "unfamiliar_terminology"
        if p[-1] - p[-2] <= self.ambiguity_margin or (
            scores.get("entropy") is not None and scores["entropy"] >= self.entropy
        ):
            return "ambiguous_classification"
        if p[-1] < self.confidence:
            return "human_review_required"
        return "confident_classification"


def validate_partitions(records, held_out_city=None):
    if not records or any(
        r.get("split") not in ("train", "validation", "test") for r in records
    ):
        raise ValueError("Each record needs a train, validation or test split")
    groups = leakage_groups(
        [
            {**r, "description": r.get("text") or r.get("description") or ""}
            for r in records
        ]
    )
    seen = {}
    for r in records:
        group = groups[r["record_id"]]
        if group in seen and seen[group] != r["split"]:
            raise ValueError("Related records cross evaluation partitions")
        seen[group] = r["split"]
        if held_out_city is not None:
            city = r.get("municipality_id")
            if (r["split"] == "test") != (city == held_out_city):
                raise ValueError(
                    "Held-out municipality must occur only in the test partition"
                )


def evaluate_predictions(
    records,
    *,
    calibration="temperature",
    policy=None,
    held_out_city=None,
    evaluation_role=None,
    protocol="fixed-predictions-v1",
    group_field="project_group_id",
    bootstrap_repeats=1000,
    ood_recall=0.95,
    seed=1729,
):
    validate_partitions(records, held_out_city)
    if bootstrap_repeats < 1:
        raise ValueError("Bootstrap repeats must be positive")
    if not 0 < ood_recall <= 1:
        raise ValueError("OOD recall must be in (0, 1]")
    role = evaluation_role or ("held-out-city" if held_out_city else "other")
    if (
        role not in ("in-domain", "held-out-city", "other")
        or (role == "held-out-city" and not held_out_city)
        or (role == "in-domain" and held_out_city)
    ):
        raise ValueError("Evaluation role is incompatible with the held-out city")
    if any(
        r.get("taxonomy_version", CURRENT_VERSION) != CURRENT_VERSION for r in records
    ):
        raise ValueError("All labels must use the current taxonomy version")
    policy = policy or AbstentionPolicy()
    train = [r for r in records if r["split"] == "train"]
    validation = [r for r in records if r["split"] == "validation"]
    test = [r for r in records if r["split"] == "test"]
    if any(not labels(r) or r.get("is_ood", False) for r in train):
        raise ValueError("Training references must have known labels")
    classes = sorted({c for r in train for c in labels(r)})
    if len(classes) < 2 or not test:
        raise ValueError(
            "At least two training classes and a test partition are required"
        )
    index = {c: i for i, c in enumerate(classes)}
    for row in [*validation, *test]:
        probability_matrix([row], classes)
    known_validation = [
        r
        for r in validation
        if len(labels(r)) == 1 and labels(r)[0] in index and not r.get("is_ood", False)
    ]
    calibrator = Calibrator(calibration)
    if calibration != "none":
        if not known_validation:
            raise ValueError(
                "Calibration requires known single-label validation records"
            )
        calibrator.fit(
            probability_matrix(known_validation, classes),
            [index[labels(r)[0]] for r in known_validation],
        )
    detector = NoveltyDetector().fit(train, classes)
    raw = probability_matrix(test, classes)
    calibrated = calibrator.transform(raw)
    decisions = []
    for row, p in zip(test, calibrated, strict=True):
        scores = detector.score(row, p)
        decisions.append(
            {
                "record_id": row["record_id"],
                "predicted_scope": classes[int(p.argmax())],
                "confidence": float(p.max()),
                "status": policy.decide(row, p, scores),
                "novelty": scores,
            }
        )
    known = [
        i
        for i, r in enumerate(test)
        if labels(r) and set(labels(r)) <= set(classes) and not r.get("is_ood", False)
    ]
    truth = [labels(test[i]) for i in known]
    predicted = [
        test[i].get("predicted_labels", [classes[int(calibrated[i].argmax())]])
        for i in known
    ]
    if any(
        not isinstance(x, list) or not all(isinstance(c, str) for c in x)
        for x in predicted
    ):
        raise ValueError("predicted_labels must be lists of strings")
    from .core import load_taxonomy

    taxonomy = load_taxonomy()
    taxonomy_parents = {
        x["id"]: x.get("parent")
        for x in [*taxonomy["scope_groups"], *taxonomy["scopes"]]
    }
    classification = (
        classification_metrics(truth, predicted, classes, taxonomy_parents)
        if known
        else {"status": "unavailable"}
    )
    city_metrics = {}
    for city in sorted(
        {str(test[i].get("municipality_id") or "unknown") for i in known}
    ):
        positions = [
            j
            for j, i in enumerate(known)
            if str(test[i].get("municipality_id") or "unknown") == city
        ]
        city_metrics[city] = classification_metrics(
            [truth[j] for j in positions],
            [predicted[j] for j in positions],
            classes,
            taxonomy_parents,
        )
    single = [i for i in known if len(labels(test[i])) == 1]
    single_labels = [labels(test[i])[0] for i in single]
    raw_report = calibration_metrics(raw[single], single_labels, classes)
    calibrated_report = calibration_metrics(calibrated[single], single_labels, classes)
    ood = {}
    for signal in (
        "entropy",
        "margin_uncertainty",
        "unsupported_terms",
        "centroid_distance",
        "nearest_distance",
        "ensemble_disagreement",
    ):
        indices = [
            i
            for i, r in enumerate(test)
            if isinstance(r.get("is_ood"), bool)
            and decisions[i]["novelty"][signal] is not None
        ]
        ood[signal] = novelty_metrics(
            [test[i]["is_ood"] for i in indices],
            [decisions[i]["novelty"][signal] for i in indices],
            recall=ood_recall,
        )
    entities = [r for r in test if "true_entities" in r and "predicted_entities" in r]
    entity_report = (
        entity_metrics(
            [r["true_entities"] for r in entities],
            [r["predicted_entities"] for r in entities],
        )
        if entities
        else {"status": "unavailable"}
    )
    groups = [
        (test[i].get("municipality_id"), test[i][group_field])
        if group_field == "project_group_id" and test[i].get(group_field) is not None
        else test[i].get(group_field)
        for i in known
    ]
    bootstrap = (
        grouped_bootstrap(
            truth, predicted, groups, classes, repeats=bootstrap_repeats, seed=seed
        )
        if known
        else {"status": "unavailable"}
    )
    accepted = [
        i for i in single if decisions[i]["status"] == "confident_classification"
    ]
    abstention = {
        "coverage": len(accepted) / len(single) if single else None,
        "risk": sum(
            classes[int(calibrated[i].argmax())] != labels(test[i])[0] for i in accepted
        )
        / len(accepted)
        if accepted
        else None,
    }
    from dataclasses import asdict

    return {
        "protocol": protocol,
        "taxonomy_version": CURRENT_VERSION,
        "classes": classes,
        "calibration": calibration,
        "evaluation_role": role,
        "held_out_city": held_out_city,
        "calibration_parameters": {"temperature": calibrator.temperature}
        if calibration == "temperature"
        else {},
        "partition_counts": {
            "train": len(train),
            "validation": len(validation),
            "test": len(test),
            "calibration_used": len(known_validation) if calibration != "none" else 0,
        },
        "policy": asdict(policy),
        "classification": classification,
        "city_metrics": city_metrics,
        "excluded_classification_n": len(test) - len(known),
        "calibration_metrics": {"raw": raw_report, "calibrated": calibrated_report},
        "novelty_metrics": ood,
        "entities": entity_report,
        "bootstrap": bootstrap,
        "abstention": abstention,
        "decisions": decisions,
    }
