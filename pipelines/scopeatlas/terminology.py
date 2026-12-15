"""Cross-municipality terminology analysis and evidence-backed mapping suggestions."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import normalize

from .core import load_taxonomy
from .preprocessing import (
    is_negated,
    normalize_text,
    normalize_with_offsets,
    original_span,
)
from .taxonomy_schema import scope_terms

DEFAULT_CONFIG = Path(__file__).with_name("terminology.json")
_ABBREVIATION = re.compile(r"\b[A-Z][A-Z0-9]{1,5}\b")
_COMMON_CAPS = {
    "AND",
    "THE",
    "FOR",
    "WITH",
    "NEW",
    "NO",
    "TO",
    "OF",
    "IN",
    "ON",
    "AT",
    "OR",
    "WORK",
}
_WORD = re.compile(r"\b[a-z][a-z0-9]+\b")


def load_config(path: Path = DEFAULT_CONFIG) -> dict:
    config = json.loads(path.read_text())
    taxonomy = load_taxonomy()
    scopes = {
        node["id"] for node in taxonomy["scopes"] if node.get("status", "active") == "active"
    } - {"other.unknown"}
    if (
        not config.get("version")
        or config.get("taxonomy_version") != taxonomy["taxonomy_version"]
    ):
        raise ValueError(
            "Terminology configuration needs a version and matching taxonomy"
        )
    if not isinstance(config.get("aliases"), list) or not isinstance(
        config.get("abbreviations"), dict
    ):
        raise TypeError("Invalid terminology aliases or abbreviations")
    for alias in config["aliases"]:
        if (
            alias.get("scope_id") not in scopes
            or not isinstance(alias.get("phrases"), list)
            or not alias["phrases"]
        ):
            raise ValueError("Aliases require a valid scope and phrases")
        if any(
            not isinstance(p, str) or not normalize_text(p) for p in alias["phrases"]
        ):
            raise ValueError("Invalid alias phrase")
    if any(
        not re.fullmatch(r"[A-Z][A-Z0-9]{1,5}", key)
        or not isinstance(value, str)
        or not value
        for key, value in config["abbreviations"].items()
    ):
        raise ValueError("Invalid abbreviation dictionary")
    return config


@lru_cache(maxsize=2048)
def _phrase(text: str) -> str:
    return normalize_text(text)


def _concepts(
    normalized: dict, phrases: list[tuple[str, str]]
) -> dict[str, list[dict]]:
    hits = []
    for phrase, scope in phrases:
        if not phrase:
            continue
        for match in re.finditer(
            r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", normalized["text"]
        ):
            span = original_span(normalized["offsets"], *match.span())
            if not is_negated(span, normalized["negations"]):
                hits.append((*match.span(), scope, span))
    evidence = defaultdict(list)
    for a, b, scope, span in hits:
        if not any(x <= a and b <= y and (x < a or b < y) for x, y, _, _ in hits):
            evidence[scope].append(
                {
                    "phrase": normalized["text"][a:b],
                    "start_char": span[0],
                    "end_char": span[1],
                }
            )
    return dict(sorted(evidence.items()))


def _terms(text: str) -> set[str]:
    words = [word for word in _WORD.findall(text) if word not in ENGLISH_STOP_WORDS]
    return set(words) | {f"{a} {b}" for a, b in pairwise(words)}


def _labels(record: dict) -> dict[str, list[str]]:
    structured = record.get("source_classifications") or {}
    result = {}
    for field in ("permit_type", "work_type"):
        values = structured.get(field)
        if values is None:
            values = (record.get("source_" + field) or "").split("|")
        if isinstance(values, str):
            values = [values]
        result[field] = sorted(
            {str(value).strip() for value in values if value and str(value).strip()}
        )
    return result


def _similarities(
    items: list[dict], limit: int, threshold: float
) -> tuple[list[dict], dict]:
    usable = [item for item in items if item["text"]]
    if len(usable) < 2:
        return [], {"method": "unavailable", "reason": "fewer than two descriptions"}
    # Scope tokens connect curated synonyms even when their surface words differ.
    documents = [
        item["text"]
        + " "
        + " ".join(
            ("concept_" + scope.replace(".", "_") + " ") * 3 for scope in item["scopes"]
        )
        for item in usable
    ]
    try:
        vectors = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True).fit_transform(
            documents
        )
    except ValueError:
        return [], {"method": "unavailable", "reason": "no usable vocabulary"}
    dimensions = min(64, vectors.shape[0] - 1, vectors.shape[1] - 1)
    if dimensions >= 2:
        vectors = normalize(
            TruncatedSVD(n_components=dimensions, random_state=1729).fit_transform(
                vectors
            )
        )
        method = "tfidf_concepts_lsa"
    else:
        method = "tfidf_concepts_cosine"
    pairs = {}
    cities = sorted({item["city"] for item in usable})
    # Search within and across cities separately so common local templates do not
    # crowd out cross-city matches. Batch queries to bound distance matrices.
    for city in cities:
        query = [i for i, item in enumerate(usable) if item["city"] == city]
        for pool in (
            query,
            [i for i, item in enumerate(usable) if item["city"] != city],
        ):
            if not pool:
                continue
            neighbors = NearestNeighbors(metric="cosine", algorithm="brute").fit(
                vectors[pool]
            )
            for start in range(0, len(query), 128):
                batch = query[start : start + 128]
                distances, indices = neighbors.kneighbors(
                    vectors[batch],
                    n_neighbors=min(len(pool), min(limit, 10) + int(pool is query)),
                )
                for index, ds, ix in zip(batch, distances, indices, strict=True):
                    left = usable[index]
                    considered = 0
                    for distance, neighbor_index in zip(ds, ix, strict=True):
                        right = usable[pool[int(neighbor_index)]]
                        if left["id"] == right["id"]:
                            continue
                        considered += 1
                        if considered > min(limit, 10):
                            break
                        score = max(0.0, min(1.0, 1.0 - float(distance)))
                        if score < threshold:
                            continue
                        a, b = sorted((left, right), key=lambda item: item["id"])
                        key = (a["id"], b["id"])
                        if key in pairs:
                            continue
                        shared = sorted(set(a["scopes"]) & set(b["scopes"]))
                        pairs[key] = {
                            "left": {
                                k: a[k]
                                for k in ("id", "city", "text", "labels", "scopes")
                            },
                            "right": {
                                k: b[k]
                                for k in ("id", "city", "text", "labels", "scopes")
                            },
                            "similarity": round(score, 6),
                            "shared_scopes": shared,
                            "cross_city": a["city"] != b["city"],
                            "exact_normalized_match": a["text"] == b["text"],
                        }
    ranked = sorted(
        pairs.values(),
        key=lambda p: (-p["similarity"], p["left"]["id"], p["right"]["id"]),
    )
    selected = [
        *[pair for pair in ranked if pair["cross_city"]][:limit],
        *[pair for pair in ranked if not pair["cross_city"]][:limit],
    ]
    return selected, {
        "method": method,
        "dimensions": dimensions if dimensions >= 2 else None,
    }


def _clusters(pairs: list[dict]) -> list[dict]:
    parent = {}
    records = {}

    def root(key):
        parent.setdefault(key, key)
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for pair in pairs:
        for record in (pair["left"], pair["right"]):
            records[record["id"]] = record
        a, b = root(pair["left"]["id"]), root(pair["right"]["id"])
        parent[b] = a
    groups = defaultdict(list)
    for key in sorted(parent):
        groups[root(key)].append(key)
    return [
        {
            "record_ids": group,
            "cities": sorted({records[rid]["city"] for rid in group}),
            "scope_ids": sorted(
                {scope for rid in group for scope in records[rid]["scopes"]}
            ),
        }
        for group in sorted(groups.values())
        if len(group) > 1
    ]


def analyze(
    records: list[dict],
    config: dict | None = None,
    *,
    limit: int = 50,
    threshold: float = 0.65,
    min_support: int = 2,
) -> dict:
    if limit < 1 or not 0 <= threshold <= 1 or min_support < 1:
        raise ValueError("Invalid analysis limits")
    config = config or load_config()
    taxonomy = load_taxonomy()
    phrases = {
        (_phrase(term), node["id"])
        for node in taxonomy["scopes"]
        for term in scope_terms(node)
    }
    phrases.update(
        (_phrase(term), alias["scope_id"])
        for alias in config["aliases"]
        for term in alias["phrases"]
    )
    phrases = sorted(phrases)
    seen, items, missing = set(), [], 0
    term_counts, label_counts, abbreviations = (
        defaultdict(Counter),
        defaultdict(Counter),
        defaultdict(Counter),
    )
    mixed_abbreviations = set()
    common_words = set(ENGLISH_STOP_WORDS) | {
        word
        for node in taxonomy["scopes"]
        for term in node["terms"]
        for word in _WORD.findall(term.lower())
    }
    mapping = defaultdict(Counter)
    scope_counts = defaultdict(Counter)
    examples = defaultdict(list)
    ordered = sorted(records, key=lambda row: str(row.get("record_id", "")))
    for record in ordered:
        rid, city = record.get("record_id"), record.get("municipality_id")
        if (
            not isinstance(rid, str)
            or not rid
            or rid in seen
            or not isinstance(city, str)
            or not city
        ):
            raise ValueError("Records require unique record_id and a municipality_id")
        seen.add(rid)
        original = (
            record.get("original_description")
            or record.get("description")
            or record.get("processed_description")
            or ""
        )
        normalized = normalize_with_offsets(original)
        text = normalized["text"]
        evidence = _concepts(normalized, phrases)
        scopes = sorted(evidence)
        for scope in scopes:
            scope_counts[scope][city] += 1
        labels = _labels(record)
        items.append(
            {"id": rid, "city": city, "text": text, "scopes": scopes, "labels": labels}
        )
        if not text:
            missing += 1
        term_counts[city].update(_terms(text))
        mixed_case = bool(re.search(r"[a-z]", original))
        for token in set(_ABBREVIATION.findall(original)):
            if token not in _COMMON_CAPS and (
                token in config["abbreviations"]
                or mixed_case
                or (len(token) <= 4 and token.lower() not in common_words)
            ):
                abbreviations[city][token] += 1
                if mixed_case:
                    mixed_abbreviations.add((city, token))
        for field, values in labels.items():
            for value in values:
                label_counts[city][(field, value)] += 1
                key = (city, field, value)
                for scope in scopes:
                    mapping[key][scope] += 1
                    if len(examples[(*key, scope)]) < 5:
                        examples[(*key, scope)].append(
                            {
                                "record_id": rid,
                                "text": text[:300],
                                "matches": evidence[scope],
                            }
                        )
    cities = sorted({item["city"] for item in items})
    sizes = Counter(item["city"] for item in items)
    city_reports = {}
    total_terms = sum(term_counts.values(), Counter())
    for city in cities:
        count = sizes[city]
        terms = []
        for term, n in term_counts[city].items():
            other_n = total_terms[term] - n
            rate = n / count
            other_rate = other_n / (len(items) - count) if len(items) > count else None
            if n >= min_support:
                terms.append(
                    {
                        "term": term,
                        "documents": n,
                        "rate": round(rate, 6),
                        "other_city_rate": round(other_rate, 6)
                        if other_rate is not None
                        else None,
                    }
                )
        terms.sort(key=lambda x: (-x["documents"], x["term"]))
        city_reports[city] = {
            "records": count,
            "terms": terms[:limit],
            "distinctive_terms": sorted(
                (term for term in terms if term["other_city_rate"] is not None),
                key=lambda term: (
                    -(term["rate"] - term["other_city_rate"]),
                    term["term"],
                ),
            )[:limit],
            "municipal_classifications": [
                {
                    "field": field,
                    "value": value,
                    "documents": n,
                    "rate": round(n / count, 6),
                }
                for (field, value), n in sorted(
                    label_counts[city].items(), key=lambda x: (-x[1], x[0])
                )
            ],
            "abbreviations": [
                {
                    "token": token,
                    "documents": n,
                    "suggested_expansion": config["abbreviations"].get(token),
                }
                for token, n in sorted(
                    abbreviations[city].items(), key=lambda x: (-x[1], x[0])
                )
                if token in config["abbreviations"]
                or (city, token) in mixed_abbreviations
                or n >= min_support
            ],
        }
    candidates, inconsistencies = [], []
    for (city, field, value), counts in sorted(mapping.items()):
        denominator = label_counts[city][(field, value)]
        ranked = sorted(counts.items(), key=lambda x: (-x[1], x[0]))
        for scope, n in ranked:
            if n >= min_support:
                candidates.append(
                    {
                        "municipality_id": city,
                        "field": field,
                        "source_value": value,
                        "scope_id": scope,
                        "support": n,
                        "source_documents": denominator,
                        "support_rate": round(n / denominator, 6),
                        "evidence": examples[(city, field, value, scope)],
                    }
                )
        if len(ranked) > 1 and ranked[1][1] >= min_support:
            inconsistencies.append(
                {
                    "municipality_id": city,
                    "field": field,
                    "source_value": value,
                    "reason": "source label associated with multiple text-derived scopes",
                    "scope_support": dict(ranked),
                }
            )
    pairs, similarity_info = _similarities(items, limit, threshold)
    scope_comparison = []
    for scope, city_counts in sorted(scope_counts.items()):
        scope_comparison.append(
            {
                "scope_id": scope,
                "cities": {
                    city: {
                        "documents": n,
                        "classifications": [
                            {"field": field, "value": value, "documents": counts[scope]}
                            for (source_city, field, value), counts in sorted(
                                mapping.items()
                            )
                            if source_city == city and counts[scope]
                        ],
                    }
                    for city, n in sorted(city_counts.items())
                },
            }
        )
    for pair in pairs:
        a, b = pair["left"]["labels"], pair["right"]["labels"]
        if pair["shared_scopes"] and any(
            a[field] and b[field] and a[field] != b[field] for field in a
        ):
            inconsistencies.append(
                {
                    "record_ids": [pair["left"]["id"], pair["right"]["id"]],
                    "cross_city": pair["cross_city"],
                    "shared_scopes": pair["shared_scopes"],
                    "reason": "similar descriptions have different municipal classifications",
                }
            )
    return {
        "config_version": config["version"],
        "taxonomy_version": config["taxonomy_version"],
        "config_sha256": hashlib.sha256(
            json.dumps(config, sort_keys=True).encode()
        ).hexdigest(),
        "input_sha256": hashlib.sha256(
            json.dumps(ordered, sort_keys=True, default=str).encode()
        ).hexdigest(),
        "parameters": {
            "limit": limit,
            "threshold": threshold,
            "min_support": min_support,
        },
        "records": len(items),
        "missing_descriptions": missing,
        "cross_city_available": len(cities) > 1,
        "cities": city_reports,
        "similarity": similarity_info,
        "similar_pairs": pairs,
        "scope_classification_comparison": scope_comparison,
        "clusters": _clusters(pairs),
        "mapping_candidates": candidates,
        "potential_inconsistencies": inconsistencies,
    }
