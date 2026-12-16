"""Train and compare construction classifiers on a fixed, validated split."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.special import expit
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score, hamming_loss
from sklearn.model_selection import GroupKFold
from sklearn.preprocessing import Normalizer
from sklearn.svm import LinearSVC

from .core import classify_rules, extract_entities, load_taxonomy
from .splits import build_manifest, fingerprint

FAMILIES = ("word", "character", "svm", "lightgbm", "sentence", "hybrid")
TASKS = ("scope", "lifecycle", "trades", "building_use")
MULTILABEL = {"scope", "trades"}
SEED = 1729


def description(row):
    return str(
        row.get("description")
        or row.get("processed_description")
        or row.get("original_description")
        or ""
    )


def _labels(row, task):
    if row.get("insufficient_information"):
        return None
    if task == "scope":
        primary = row.get("primary_scope") or row.get("scope_id")
        return sorted({primary, *row.get("secondary_scopes", [])}) if primary else None
    if task == "trades":
        return (
            sorted(set(row["trades"])) if isinstance(row.get("trades"), list) else None
        )
    value = row.get("construction_lifecycle" if task == "lifecycle" else task)
    return [value] if value else None


def _vocabulary(taxonomy):
    return {
        "scope": {
            s["id"] for s in taxonomy["scopes"] if s.get("status", "active") == "active"
        },
        "lifecycle": set(taxonomy["lifecycle"]),
        "trades": set(taxonomy["trades"]),
        "building_use": set(taxonomy["building_use"]),
    }


def validate_rows(rows, taxonomy):
    if not rows:
        raise ValueError("No annotations supplied")
    vocab = _vocabulary(taxonomy)
    for row in rows:
        if (
            row.get("annotation_status") != "approved"
            or "weak_label" in row
            or row.get("dataset_kind") == "gold"
            or row.get("taxonomy_version") != taxonomy["taxonomy_version"]
            or not description(row).strip()
        ):
            raise ValueError(
                "Training requires approved, current taxonomy training annotations with descriptions; gold and weak labels are excluded"
            )
        for task in TASKS:
            labels = _labels(row, task)
            if labels is not None and not set(labels) <= vocab[task]:
                raise ValueError(f"Unknown {task} labels for {row.get('record_id')}")


def split_rows(rows, manifest, fold):
    if manifest.get("schema_version") != 1 or manifest.get(
        "dataset_sha256"
    ) != fingerprint(rows):
        raise ValueError("Split manifest does not match the annotation dataset")
    params = manifest["parameters"]
    expected = build_manifest(
        rows,
        manifest["method"],
        manifest["seed"],
        test_fraction=params["test_fraction"],
        cutoff=params["cutoff"],
        seeds=params["sampling_seeds"] if manifest["method"] == "adaptation" else None,
        budgets=params["budgets"] if manifest["method"] == "adaptation" else None,
    )
    if manifest != expected:
        raise ValueError("Split manifest differs from its reproducible definition")
    if fold < 0 or fold >= len(manifest["folds"]):
        raise ValueError("Fold index is out of range")
    partition = manifest["folds"][fold]
    indexed = {r["record_id"]: r for r in rows}
    if partition.get("unavailable"):
        raise ValueError(f"Split is unavailable: {partition['unavailable']}")
    train = partition.get("train_record_ids", [])
    test = partition["test_record_ids"]
    if not train or not test or set(train) & set(test):
        raise ValueError("A nonempty, disjoint training and test partition is required")
    groups = manifest["leakage_groups"]
    if {groups[i] for i in train} & {groups[i] for i in test}:
        raise ValueError("Training and test partitions share leakage groups")
    return [indexed[i] for i in train], [indexed[i] for i in test], groups


def encode(texts, encoder_path):
    if not encoder_path or not Path(encoder_path).is_dir():
        raise ValueError("A local sentence encoder directory is required")
    from sentence_transformers import SentenceTransformer

    encoder = SentenceTransformer(
        str(encoder_path), local_files_only=True, device="cpu"
    )
    return np.asarray(
        encoder.encode(texts, normalize_embeddings=True, show_progress_bar=False),
        dtype=float,
    )


def linguistic(texts):
    result = []
    for text in texts:
        entities = extract_entities(text)
        counts = {}
        for entity in entities:
            if not entity.get("negated"):
                key = "entity:" + entity["type"]
                counts[key] = counts.get(key, 0) + 1
        counts.update(
            {
                "length": len(text),
                "words": len(text.split()),
                "digits": sum(c.isdigit() for c in text),
                "punctuation": sum(not c.isalnum() and not c.isspace() for c in text),
            }
        )
        result.append(counts)
    return result


def numeric_features(texts, embeddings, vectorizer=None):
    from sklearn.feature_extraction import DictVectorizer

    features = linguistic(texts)
    if vectorizer is None:
        vectorizer = DictVectorizer(sparse=False)
        extra = vectorizer.fit_transform(features)
    else:
        extra = vectorizer.transform(features)
    return np.hstack([embeddings, extra]), vectorizer


def _text_features(family):
    if family == "character":
        return TfidfVectorizer(
            analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True
        )
    return TfidfVectorizer(
        ngram_range=(1, 2), sublinear_tf=True, strip_accents="unicode"
    )


@dataclass
class BinaryHeads:
    labels: list[str]
    models: list = field(default_factory=list)

    def fit(self, x, targets, family):
        for label in self.labels:
            y = np.asarray([int(label in values) for values in targets])
            if len(set(y)) == 1:
                model = DummyClassifier(strategy="constant", constant=int(y[0]))
            elif family == "svm":
                model = LinearSVC(
                    class_weight="balanced", random_state=SEED, max_iter=5000
                )
            elif family == "lightgbm":
                from lightgbm import LGBMClassifier

                model = LGBMClassifier(
                    n_estimators=100,
                    class_weight="balanced",
                    random_state=SEED,
                    n_jobs=1,
                    verbosity=-1,
                    min_child_samples=2,
                )
            else:
                model = LogisticRegression(
                    class_weight="balanced", max_iter=1000, random_state=SEED
                )
            model.fit(x, y)
            self.models.append(model)
        return self

    def scores(self, x):
        columns = []
        for model in self.models:
            if isinstance(model, LinearSVC):
                columns.append(expit(model.decision_function(x)))
            else:
                probs = model.predict_proba(x)
                classes = list(model.classes_)
                columns.append(
                    probs[:, classes.index(1)] if 1 in classes else np.zeros(x.shape[0])
                )
        return np.column_stack(columns)


@dataclass
class BaseModel:
    family: str
    heads: BinaryHeads
    transformer: object = None

    def fit(self, texts, embeddings, targets):
        if self.family in ("word", "character", "svm"):
            self.transformer = _text_features(self.family)
            x = self.transformer.fit_transform(texts)
        elif self.family == "lightgbm":
            x, self.transformer = numeric_features(texts, embeddings)
        else:
            x = embeddings
        self.heads.fit(x, targets, self.family)
        return self

    def scores(self, texts, embeddings):
        if self.family in ("word", "character", "svm"):
            x = self.transformer.transform(texts)
        elif self.family == "lightgbm":
            x, _ = numeric_features(texts, embeddings, self.transformer)
        else:
            x = embeddings
        return self.heads.scores(x)


def rule_features(texts, task, labels):
    taxonomy = load_taxonomy()
    parents = {s["id"]: s["lifecycle"] for s in taxonomy["scopes"]}
    values = []
    for text in texts:
        result = classify_rules(text, taxonomy)
        scopes = [
            result["primary_scope"]["scope_id"],
            *[s["scope_id"] for s in result["secondary_scopes"]],
        ]
        if task == "scope":
            matched = set(scopes)
        elif task == "lifecycle":
            matched = {
                result["construction_lifecycle"],
                *[parents[s] for s in scopes if s in parents],
            }
        elif task == "trades":
            terms = set(result["evidence_terms"])
            matched = {label for label in labels if label.replace("_", " ") in terms}
        else:
            matched = {
                label for label in labels if label.replace("_", " ") in text.lower()
            }
        from .construction_entities import ENTITY_TYPES

        counts = dict.fromkeys(ENTITY_TYPES, 0)
        for entity in result["extracted_entities"]:
            if not entity.get("negated") and entity["type"] in counts:
                counts[entity["type"]] += 1
        values.append(
            [float(label in matched) for label in labels] + list(counts.values())
        )
    return np.asarray(values)


@dataclass
class TaskModel:
    task: str
    labels: list[str]
    base: BaseModel | None = None
    semantic: BaseModel | None = None
    meta: BinaryHeads | None = None
    prototypes: np.ndarray | None = None

    def scores(self, texts, embeddings):
        if self.meta is not None:
            features = np.hstack(
                [
                    self.base.scores(texts, embeddings),
                    self.semantic.scores(texts, embeddings),
                    rule_features(texts, self.task, self.labels),
                ]
            )
            return self.meta.scores(features)
        return self.base.scores(texts, embeddings)


def _base(family, labels, texts, embeddings, targets):
    return BaseModel(family, BinaryHeads(labels)).fit(texts, embeddings, targets)


def fit_task(task, family, texts, embeddings, targets, groups):
    labels = sorted({label for target in targets for label in target})
    if not labels or len(targets) < 2:
        raise ValueError(
            f"Task {task} needs at least two labeled training records and one label"
        )
    model = TaskModel(task, labels)
    if family == "hybrid":
        unique = len(set(groups))
        if unique < 2:
            raise ValueError(
                "Hybrid stacking requires at least two independent training groups"
            )
        oof = np.zeros((len(texts), 2 * len(labels)))
        for train, valid in GroupKFold(n_splits=min(5, unique)).split(
            texts, groups=groups
        ):
            tt, vt = [texts[i] for i in train], [texts[i] for i in valid]
            te, ve = embeddings[train], embeddings[valid]
            ty = [targets[i] for i in train]
            classical = _base("word", labels, tt, te, ty)
            semantic = _base("sentence", labels, tt, te, ty)
            oof[valid] = np.hstack([classical.scores(vt, ve), semantic.scores(vt, ve)])
        features = np.hstack([oof, rule_features(texts, task, labels)])
        model.meta = BinaryHeads(labels).fit(features, targets, "word")
        model.base = _base("word", labels, texts, embeddings, targets)
        model.semantic = _base("sentence", labels, texts, embeddings, targets)
    else:
        model.base = _base(family, labels, texts, embeddings, targets)
    if family in ("sentence", "hybrid"):
        model.prototypes = Normalizer().fit_transform(
            np.asarray(
                [
                    np.mean(
                        embeddings[
                            [i for i, target in enumerate(targets) if label in target]
                        ],
                        axis=0,
                    )
                    for label in labels
                ]
            )
        )
    return model


def decode(task_model, scores, threshold=0.5):
    predictions = []
    for values in scores:
        if task_model.task in MULTILABEL:
            labels = [
                label
                for label, value in zip(task_model.labels, values, strict=True)
                if value >= threshold
            ]
            if task_model.task == "scope" and not labels:
                labels = [task_model.labels[int(np.argmax(values))]]
        else:
            labels = [task_model.labels[int(np.argmax(values))]]
        predictions.append(labels)
    return predictions


def ancestors(scope_ids, taxonomy):
    parents = {
        node["id"]: node.get("parent")
        for node in [*taxonomy["scope_groups"], *taxonomy["scopes"]]
    }
    result = set()
    for scope in scope_ids:
        parent = parents.get(scope)
        while parent:
            result.add(parent)
            parent = parents.get(parent)
    return sorted(result)


@dataclass
class TrainingBundle:
    family: str
    tasks: dict[str, TaskModel]
    encoder_path: str | None
    taxonomy_version: str
    threshold: float
    metadata: dict
    reference_ids: list[str] = field(default_factory=list)
    reference_texts: list[str] = field(default_factory=list)
    reference_embeddings: np.ndarray | None = None

    def _embeddings(self, texts):
        if self.encoder_path:
            from .onnx_export import source_hash

            if source_hash(Path(self.encoder_path)) != self.metadata["encoder_sha256"]:
                raise ValueError(
                    "Local sentence encoder differs from the training encoder"
                )
        return (
            encode(texts, self.encoder_path)
            if self.encoder_path
            else np.empty((len(texts), 0))
        )

    def predict(self, texts, neighbors=0):
        taxonomy = load_taxonomy()
        if taxonomy["taxonomy_version"] != self.taxonomy_version:
            raise ValueError("Model taxonomy differs from the current taxonomy")
        embeddings = self._embeddings(texts)
        scores = {
            task: model.scores(texts, embeddings) for task, model in self.tasks.items()
        }
        labels = {
            task: decode(model, scores[task], self.threshold)
            for task, model in self.tasks.items()
        }
        result = []
        for i, text in enumerate(texts):
            item = {"description": text, "predictions": {}, "scores": {}}
            for task, model in self.tasks.items():
                item["predictions"][task] = (
                    labels[task][i] if task in MULTILABEL else labels[task][i][0]
                )
                item["scores"][task] = dict(
                    zip(model.labels, map(float, scores[task][i]), strict=True)
                )
                if model.prototypes is not None:
                    similarities = model.prototypes @ embeddings[i]
                    item.setdefault("prototype_similarity", {})[task] = dict(
                        zip(model.labels, map(float, similarities), strict=True)
                    )
            if "scope" in labels:
                scope_scores = scores["scope"][i]
                ranked = sorted(
                    labels["scope"][i],
                    key=lambda s: (
                        -scope_scores[self.tasks["scope"].labels.index(s)],
                        s,
                    ),
                )
                item["primary_scope"] = ranked[0]
                item["secondary_scopes"] = ranked[1:]
                item["scope_ancestors"] = ancestors(labels["scope"][i], taxonomy)
                if "lifecycle" in labels:
                    expected = {
                        s["lifecycle"]
                        for s in taxonomy["scopes"]
                        if s["id"] in labels["scope"][i]
                    }
                    item["lifecycle_scope_conflict"] = (
                        labels["lifecycle"][i][0] not in expected
                    )
            if neighbors:
                if self.reference_embeddings is None:
                    raise ValueError(
                        "Similarity retrieval requires a semantic or hybrid model"
                    )
                similarities = self.reference_embeddings @ embeddings[i]
                order = np.argsort(-similarities, kind="stable")[:neighbors]
                item["neighbors"] = [
                    {
                        "record_id": self.reference_ids[j],
                        "description": self.reference_texts[j],
                        "similarity": float(similarities[j]),
                    }
                    for j in order
                ]
            result.append(item)
        return result


def train_family(
    rows, manifest, fold=0, family="word", tasks=TASKS, encoder_path=None, threshold=0.5
):
    if (
        family not in FAMILIES
        or not tasks
        or len(set(tasks)) != len(tasks)
        or any(t not in TASKS for t in tasks)
    ):
        raise ValueError("Unknown family or tasks")
    if not 0 < threshold < 1:
        raise ValueError("Threshold must be between zero and one")
    taxonomy = load_taxonomy()
    validate_rows(rows, taxonomy)
    train, test, groups = split_rows(rows, manifest, fold)
    semantic = family in ("lightgbm", "sentence", "hybrid")
    if semantic and not encoder_path:
        raise ValueError("This family requires a local sentence encoder")
    if not semantic and encoder_path:
        raise ValueError("An encoder is only used by semantic families")
    encoder_path = str(Path(encoder_path).resolve()) if encoder_path else None
    encoder_sha256 = None
    if semantic:
        from .onnx_export import source_hash

        encoder_sha256 = source_hash(Path(encoder_path))
    train_text = [description(r) for r in train]
    test_text = [description(r) for r in test]
    train_embeddings = (
        encode(train_text, encoder_path) if semantic else np.empty((len(train), 0))
    )
    test_embeddings = (
        encode(test_text, encoder_path) if semantic else np.empty((len(test), 0))
    )
    models, reports = {}, {}
    for task in tasks:
        indices = [i for i, row in enumerate(train) if _labels(row, task) is not None]
        targets = [_labels(train[i], task) for i in indices]
        model = fit_task(
            task,
            family,
            [train_text[i] for i in indices],
            train_embeddings[indices],
            targets,
            [groups[train[i]["record_id"]] for i in indices],
        )
        models[task] = model
        test_indices = [
            i for i, row in enumerate(test) if _labels(row, task) is not None
        ]
        report = {
            "train_n": len(indices),
            "test_n": len(test_indices),
            "labels": model.labels,
        }
        if test_indices:
            truth = [_labels(test[i], task) for i in test_indices]
            scores = model.scores(
                [test_text[i] for i in test_indices], test_embeddings[test_indices]
            )
            predicted = decode(model, scores, threshold)
            if task in MULTILABEL:
                from sklearn.preprocessing import MultiLabelBinarizer

                binarizer = MultiLabelBinarizer()
                y = binarizer.fit_transform(truth + predicted)
                n = len(truth)
                report.update(
                    micro_f1=float(
                        f1_score(y[:n], y[n:], average="micro", zero_division=0)
                    ),
                    macro_f1=float(
                        f1_score(y[:n], y[n:], average="macro", zero_division=0)
                    ),
                    hamming_loss=float(hamming_loss(y[:n], y[n:])),
                )
            else:
                actual, guessed = [x[0] for x in truth], [x[0] for x in predicted]
                report.update(
                    accuracy=float(accuracy_score(actual, guessed)),
                    macro_f1=float(
                        f1_score(actual, guessed, average="macro", zero_division=0)
                    ),
                )
        reports[task] = report
    metadata = {
        "family": family,
        "tasks": list(tasks),
        "fold": fold,
        "split_method": manifest["method"],
        "dataset_sha256": manifest["dataset_sha256"],
        "manifest_sha256": hashlib.sha256(
            json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest(),
        "taxonomy_version": taxonomy["taxonomy_version"],
        "seed": SEED,
        "threshold": threshold,
        "encoder_path": encoder_path,
        "encoder_sha256": encoder_sha256,
        "evaluation": reports,
        "score_note": "Independent binary scores; SVM sigmoid scores are not calibrated probabilities.",
    }
    bundle = TrainingBundle(
        family, models, encoder_path, taxonomy["taxonomy_version"], threshold, metadata
    )
    if family in ("sentence", "hybrid"):
        bundle.reference_ids = [r["record_id"] for r in train]
        bundle.reference_texts = train_text
        bundle.reference_embeddings = train_embeddings
    return bundle
