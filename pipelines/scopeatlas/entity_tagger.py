"""Optional supervised BIO token tagging for construction entities."""

from __future__ import annotations

import re

import numpy as np
from sklearn.feature_extraction import DictVectorizer
from sklearn.linear_model import LogisticRegression

from .construction_entities import ENTITY_TYPES

_TOKEN = re.compile(r"\w+(?:[-’']\w+)*|[^\w\s]", re.UNICODE)


def tokenize(text):
    return [(m.group(), m.start(), m.end()) for m in _TOKEN.finditer(text)]


def _features(tokens, i):
    word = tokens[i][0]
    lower = word.lower()
    return {
        "word": lower,
        "prefix2": lower[:2],
        "suffix2": lower[-2:],
        "suffix3": lower[-3:],
        "suffix4": lower[-4:],
        "title": word.istitle(),
        "upper": word.isupper(),
        "digit": word.isdigit(),
        "previous": tokens[i - 1][0].lower() if i else "<START>",
        "next": tokens[i + 1][0].lower() if i + 1 < len(tokens) else "<END>",
    }


def _allowed(previous, current):
    if not current.startswith("I-"):
        return True
    kind = current[2:]
    return previous in ("B-" + kind, "I-" + kind)


def _decode(log_probabilities, tags):
    """Find the highest-scoring valid BIO sequence."""
    n, count = log_probabilities.shape
    if not n:
        return []
    scores = np.asarray(log_probabilities[0], dtype=float).copy()
    scores[[i for i, tag in enumerate(tags) if tag.startswith("I-")]] = -np.inf
    back = []
    for position in range(1, n):
        next_scores = np.full(count, -np.inf)
        previous_indices = np.zeros(count, dtype=int)
        for j, current in enumerate(tags):
            allowed = [
                i for i, previous in enumerate(tags) if _allowed(previous, current)
            ]
            if allowed:
                best = max(allowed, key=lambda i: scores[i])
                next_scores[j] = scores[best] + log_probabilities[position, j]
                previous_indices[j] = best
        scores = next_scores
        back.append(previous_indices)
    current = int(scores.argmax())
    result = [current]
    for previous in reversed(back):
        current = int(previous[current])
        result.append(current)
    return list(reversed(result))


class EntityTagger:
    """Train on source-aligned spans and predict candidates with constrained BIO decoding."""

    format_version = 1

    def fit(self, records):
        features, targets = [], []
        for record in records:
            if record.get("annotation_status", "approved") != "approved":
                raise ValueError("Token training requires approved annotations")
            text = record["text"]
            if not isinstance(text, str):
                raise TypeError("Training text must be a string")
            tokens = tokenize(text)
            spans = record["entities"]
            if not isinstance(spans, list):
                raise TypeError("entities must be a list")
            tags = ["O"] * len(tokens)
            starts = {start: i for i, (_, start, _) in enumerate(tokens)}
            ends = {end: i for i, (_, _, end) in enumerate(tokens)}
            for span in spans:
                start, end, kind = span["start_char"], span["end_char"], span["type"]
                if kind not in ENTITY_TYPES or start not in starts or end not in ends:
                    raise ValueError("Entity type or token boundaries are invalid")
                a, b = starts[start], ends[end]
                if b < a or any(tag != "O" for tag in tags[a : b + 1]):
                    raise ValueError("Training entities must be nonoverlapping")
                tags[a : b + 1] = ["B-" + kind, *(["I-" + kind] * (b - a))]
            features.extend(_features(tokens, i) for i in range(len(tokens)))
            targets.extend(tags)
        if "O" not in targets or not any(tag.startswith("B-") for tag in targets):
            raise ValueError("Training requires entity and nonentity token examples")
        self.vectorizer = DictVectorizer()
        x = self.vectorizer.fit_transform(features)
        self.classifier = LogisticRegression(C=4, max_iter=1000, random_state=1729)
        self.classifier.fit(x, targets)
        return self

    def predict(self, text, min_confidence=0.75):
        if not 0 <= min_confidence <= 1:
            raise ValueError("Confidence threshold must be in [0, 1]")
        tokens = tokenize(text)
        if not tokens:
            return []
        x = self.vectorizer.transform(
            [_features(tokens, i) for i in range(len(tokens))]
        )
        probabilities = self.classifier.predict_proba(x)
        classes = list(self.classifier.classes_)
        indices = _decode(np.log(np.clip(probabilities, 1e-15, 1)), classes)
        result = []
        i = 0
        while i < len(tokens):
            tag = classes[indices[i]]
            if not tag.startswith("B-"):
                i += 1
                continue
            end = i + 1
            kind = tag[2:]
            while end < len(tokens) and classes[indices[end]] == "I-" + kind:
                end += 1
            confidence = float(
                np.mean([probabilities[j, indices[j]] for j in range(i, end)])
            )
            if confidence >= min_confidence:
                a, b = tokens[i][1], tokens[end - 1][2]
                result.append(
                    {
                        "type": kind,
                        "text": text[a:b],
                        "start_char": a,
                        "end_char": b,
                        "extraction_method": "token_classifier",
                        "status": "candidate_unreviewed",
                        "token_confidence": confidence,
                    }
                )
            i = end
        return result
