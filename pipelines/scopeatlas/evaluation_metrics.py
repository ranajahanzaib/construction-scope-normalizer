"""Metrics for fixed predictions and grouped evaluation samples."""

from __future__ import annotations

import math
from collections import defaultdict

import numpy as np
from scipy.optimize import linear_sum_assignment
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    hamming_loss,
    log_loss,
    precision_recall_fscore_support,
    roc_auc_score,
    roc_curve,
)


def classification_metrics(truth, predicted, classes, parents=None):
    """Measure single-label, multi-label and optional hierarchy predictions."""
    if not truth or len(truth) != len(predicted):
        raise ValueError("Nonempty, aligned labels are required")
    true_sets = [set(x) for x in truth]
    pred_sets = [set(x) for x in predicted]
    if any((a | b) - set(classes) for a, b in zip(true_sets, pred_sets, strict=True)):
        raise ValueError("Labels outside the declared class set")
    yt = np.array([[c in x for c in classes] for x in true_sets], dtype=int)
    yp = np.array([[c in x for c in classes] for x in pred_sets], dtype=int)
    precision, recall, f1, support = precision_recall_fscore_support(
        yt, yp, average=None, zero_division=0
    )
    result = {
        "n": len(truth),
        "class_support": dict(zip(classes, map(int, support), strict=True)),
        "per_class": {
            c: {"precision": float(p), "recall": float(r), "f1": float(f)}
            for c, p, r, f in zip(classes, precision, recall, f1, strict=True)
        },
        "macro_f1": float(f1_score(yt, yp, average="macro", zero_division=0)),
        "micro_f1": float(f1_score(yt, yp, average="micro", zero_division=0)),
        "weighted_f1": float(f1_score(yt, yp, average="weighted", zero_division=0)),
        "hamming_loss": float(hamming_loss(yt, yp)),
        "exact_match": float(
            np.mean([a == b for a, b in zip(true_sets, pred_sets, strict=True)])
        ),
    }
    if all(len(x) == 1 for x in [*true_sets, *pred_sets]):
        a = [next(iter(x)) for x in true_sets]
        b = [next(iter(x)) for x in pred_sets]
        result.update(
            accuracy=float(accuracy_score(a, b)),
            balanced_accuracy=float(balanced_accuracy_score(a, b)),
            confusion_matrix=confusion_matrix(a, b, labels=classes).tolist(),
            confusion_labels=list(classes),
        )
    if parents is not None:

        def ancestors(labels):
            expanded = set()
            for label in labels:
                seen = set()
                while label:
                    if label in seen:
                        raise ValueError("Hierarchy contains a cycle")
                    seen.add(label)
                    expanded.add(label)
                    label = parents.get(label)
            return expanded

        a, b = [ancestors(x) for x in true_sets], [ancestors(x) for x in pred_sets]
        overlap = sum(len(x & y) for x, y in zip(a, b, strict=True))
        p = overlap / sum(map(len, b)) if any(b) else None
        r = overlap / sum(map(len, a)) if any(a) else None
        result["hierarchical"] = {
            "precision": p,
            "recall": r,
            "f1": 2 * p * r / (p + r)
            if p is not None and r is not None and p + r
            else (0.0 if p == r == 0 else None),
        }
    return result


def calibration_metrics(probabilities, labels, classes, bins=10):
    p = np.asarray(probabilities, dtype=float)
    if not len(labels):
        return {"status": "unavailable", "reason": "No known-label examples"}
    if bins < 1:
        raise ValueError("Bin count must be positive")
    index = {c: i for i, c in enumerate(classes)}
    y = np.array([index[c] for c in labels])
    predicted = p.argmax(axis=1)
    confidence = p.max(axis=1)
    correct = predicted == y
    one_hot = np.eye(len(classes))[y]
    reliability = []
    ece = 0.0
    for i in range(bins):
        lo, hi = i / bins, (i + 1) / bins
        mask = (confidence >= lo) & (
            (confidence < hi) if i < bins - 1 else (confidence <= hi)
        )
        n = int(mask.sum())
        acc = float(correct[mask].mean()) if n else None
        conf = float(confidence[mask].mean()) if n else None
        if n:
            ece += n / len(y) * abs(acc - conf)
        reliability.append(
            {"lower": lo, "upper": hi, "n": n, "accuracy": acc, "confidence": conf}
        )
    risk = []
    order = np.argsort(-confidence, kind="stable")
    cumulative = np.cumsum(correct[order])
    for i, position in enumerate(order):
        if i + 1 < len(order) and confidence[order[i + 1]] == confidence[position]:
            continue
        risk.append(
            {
                "threshold": float(confidence[position]),
                "coverage": (i + 1) / len(y),
                "risk": float(1 - cumulative[i] / (i + 1)),
            }
        )
    return {
        "status": "evaluated",
        "n": len(y),
        "ece": float(ece),
        "brier": float(np.mean(np.sum((p - one_hot) ** 2, axis=1))),
        "nll": float(log_loss(y, p, labels=list(range(len(classes))))),
        "reliability": reliability,
        "risk_coverage": risk,
    }


def novelty_metrics(truth, scores, recall=0.95):
    if not 0 < recall <= 1:
        raise ValueError("Recall must be in (0, 1]")
    if not truth or len(set(truth)) < 2:
        return {
            "status": "unavailable",
            "reason": "Both known and unfamiliar examples are required",
        }
    fpr, tpr, thresholds = roc_curve(truth, scores, drop_intermediate=False)
    index = next(i for i, value in enumerate(tpr) if value >= recall)
    return {
        "status": "evaluated",
        "n": len(truth),
        "auroc": float(roc_auc_score(truth, scores)),
        "auprc": float(average_precision_score(truth, scores)),
        "fpr_at_recall": float(fpr[index]),
        "requested_recall": recall,
        "achieved_recall": float(tpr[index]),
        "threshold": float(thresholds[index])
        if math.isfinite(thresholds[index])
        else None,
    }


def entity_metrics(truth, predicted, overlap=0.5):
    """Match source spans one-to-one, using maximum overlap for relaxed matches."""
    if len(truth) != len(predicted) or not 0 < overlap <= 1:
        raise ValueError("Aligned entity lists and a valid overlap are required")
    exact = relaxed = typed = quantity_n = quantity_correct = unit_correct = 0
    true_n = sum(map(len, truth))
    pred_n = sum(map(len, predicted))
    for actual, guessed in zip(truth, predicted, strict=True):

        def iou(a, b):
            start, end = (
                max(a["start_char"], b["start_char"]),
                min(a["end_char"], b["end_char"]),
            )
            union = max(a["end_char"], b["end_char"]) - min(
                a["start_char"], b["start_char"]
            )
            return max(0, end - start) / union if union > 0 else 0.0

        exact_pairs = np.array(
            [
                [
                    int(
                        a["start_char"] == b["start_char"]
                        and a["end_char"] == b["end_char"]
                        and a["type"] == b["type"]
                    )
                    for b in guessed
                ]
                for a in actual
            ]
        )
        if actual and guessed:
            ri, ci = linear_sum_assignment(exact_pairs, maximize=True)
            exact += int(exact_pairs[ri, ci].sum())
            # A valid match outweighs all possible IoU tie breakers.
            weights = np.array([[iou(a, b) for b in guessed] for a in actual])
            valid = weights >= overlap
            ri, ci = linear_sum_assignment(
                valid * (min(len(actual), len(guessed)) + 1) + weights * valid,
                maximize=True,
            )
            for i, j in zip(ri, ci, strict=True):
                if not valid[i, j]:
                    continue
                relaxed += 1
                a, b = actual[i], guessed[j]
                typed += int(a["type"] == b["type"])
                if a.get("normalized_value") is not None:
                    quantity_n += 1
                    quantity_correct += int(
                        b.get("normalized_value") is not None
                        and math.isclose(
                            float(a["normalized_value"]),
                            float(b["normalized_value"]),
                            rel_tol=1e-6,
                        )
                    )
                    unit_correct += int(
                        a.get("normalized_unit") is not None
                        and a.get("normalized_unit") == b.get("normalized_unit")
                    )

    def rates(matches):
        p = matches / pred_n if pred_n else None
        r = matches / true_n if true_n else None
        f = 2 * matches / (true_n + pred_n) if true_n + pred_n else None
        return {"precision": p, "recall": r, "f1": f}

    return {
        "true_n": true_n,
        "predicted_n": pred_n,
        "exact_span": rates(exact),
        "relaxed_span": rates(relaxed),
        "relaxed_iou_threshold": overlap,
        "entity_type_accuracy": typed / relaxed if relaxed else None,
        "quantity_support": quantity_n,
        "quantity_accuracy": quantity_correct / quantity_n if quantity_n else None,
        "unit_normalization_accuracy": unit_correct / quantity_n
        if quantity_n
        else None,
    }


def grouped_bootstrap(truth, predicted, groups, classes, *, repeats=1000, seed=1729):
    if len(truth) != len(predicted) or len(truth) != len(groups) or repeats < 1:
        raise ValueError("Aligned samples and positive bootstrap repeats are required")
    grouped = defaultdict(list)
    for i, group in enumerate(groups):
        if group is None or group == "":
            return {"status": "unavailable", "reason": "Every record needs a group"}
        grouped[str(group)].append(i)
    if len(grouped) < 2:
        return {"status": "unavailable", "reason": "At least two groups are required"}
    rng = np.random.default_rng(seed)
    keys = sorted(grouped)
    yt = np.array([[c in x for c in classes] for x in truth], dtype=bool)
    yp = np.array([[c in x for c in classes] for x in predicted], dtype=bool)
    scores = []
    for _ in range(repeats):
        indices = [
            i
            for j in rng.integers(0, len(keys), size=len(keys))
            for i in grouped[keys[j]]
        ]
        a, b = yt[indices], yp[indices]
        denominator = a.sum(axis=0) + b.sum(axis=0)
        scores.append(
            float(
                np.divide(
                    2 * (a & b).sum(axis=0),
                    denominator,
                    out=np.zeros(len(classes), dtype=float),
                    where=denominator > 0,
                ).mean()
            )
        )
    return {
        "status": "evaluated",
        "metric": "macro_f1",
        "groups": len(keys),
        "repeats": repeats,
        "seed": seed,
        "confidence": 0.95,
        "lower": float(np.quantile(scores, 0.025)),
        "upper": float(np.quantile(scores, 0.975)),
    }


def generalization_gap(in_domain, held_out):
    if (
        in_domain.get("evaluation_role") != "in-domain"
        or held_out.get("evaluation_role") != "held-out-city"
    ):
        return {
            "status": "unavailable",
            "reason": "In-domain and held-out-city reports are required",
        }
    required = ("protocol", "taxonomy_version", "classes", "calibration")
    if any(
        k not in in_domain or k not in held_out or in_domain[k] != held_out[k]
        for k in required
    ):
        return {
            "status": "unavailable",
            "reason": "Evaluation protocols or label definitions differ",
        }
    a = in_domain.get("classification", {}).get("macro_f1")
    b = held_out.get("classification", {}).get("macro_f1")
    if a is None or b is None:
        return {"status": "unavailable", "reason": "Comparable macro F1 is missing"}
    return {
        "status": "evaluated",
        "in_domain_macro_f1": a,
        "held_out_macro_f1": b,
        "gap": a - b,
    }
