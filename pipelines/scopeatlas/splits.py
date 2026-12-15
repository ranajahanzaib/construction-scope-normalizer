"""Deterministic evaluation partitions and leakage groups."""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
from collections import Counter, defaultdict
from datetime import datetime

from .preprocessing import normalize_text

FEATURE_SETS = ("description", "entities", "municipal", "source_categories", "semantic")
GROUPING_RULES = {
    "exact": "normalized nonempty description",
    "near": "token-set Jaccard >= 0.85 with at least four distinct tokens",
    "template": "municipality-scoped descriptions with numeric runs replaced by a placeholder, at least four tokens",
    "project": "municipality-scoped project_group_id or explicit global_project_group_id",
    "closure": "connected components across all matching relationships",
}


def fingerprint(records: list[dict]) -> str:
    encoded = json.dumps(
        sorted(records, key=lambda r: r["record_id"]),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(encoded.encode()).hexdigest()


def _leakage_analysis(records: list[dict]):
    ids = [r["record_id"] for r in records]
    if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("record_id must be a unique nonempty string")
    parent = {i: i for i in ids}
    evidence = []

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def join(a, b):
        a, b = root(a), root(b)
        if a != b:
            parent[max(a, b)] = min(a, b)

    keys = {}
    postings = defaultdict(list)
    token_sets = {}
    token_representatives = {}
    ordered = sorted(records, key=lambda r: r["record_id"])
    texts = {
        row["record_id"]: normalize_text(
            row.get("processed_description")
            or row.get("original_description")
            or row.get("description")
            or ""
        )
        for row in ordered
    }
    tokens_by_id = {rid: set(re.findall(r"\w+", text)) for rid, text in texts.items()}
    frequency = Counter(token for tokens in tokens_by_id.values() for token in tokens)
    for row in ordered:
        rid = row["record_id"]
        city = str(row.get("municipality_id") or "unknown")
        text = texts[rid]
        matches = []
        if text:
            matches.append(("exact", text))
        if row.get("project_group_id"):
            matches.append(("project", city, str(row["project_group_id"])))
        if row.get("global_project_group_id"):
            matches.append(("global_project", str(row["global_project_group_id"])))
        tokens = tokens_by_id[rid]
        if len(tokens) >= 4 and re.search(r"\d", text):
            matches.append(("template", city, re.sub(r"\d+", "#", text)))
        for key in matches:
            if key in keys:
                join(rid, keys[key])
                evidence.append({"kind": key[0], "record_ids": [keys[key], rid]})
            else:
                keys[key] = rid
        if len(tokens) >= 4:
            signature = frozenset(tokens)
            if signature in token_representatives:
                join(rid, token_representatives[signature])
                evidence.append(
                    {
                        "kind": "near",
                        "record_ids": [token_representatives[signature], rid],
                    }
                )
                continue
            # Prefix filtering avoids comparing every pair sharing a common word.
            prefix_length = len(tokens) - math.ceil(0.85 * len(tokens)) + 1
            prefix = sorted(tokens, key=lambda token: (frequency[token], token))[
                :prefix_length
            ]
            candidates = set()
            for token in prefix:
                candidates.update(postings[token])
            for other in sorted(candidates):
                other_tokens = token_sets[other]
                if (
                    min(len(tokens), len(other_tokens))
                    / max(len(tokens), len(other_tokens))
                    < 0.85
                ):
                    continue
                if len(tokens & other_tokens) / len(tokens | other_tokens) >= 0.85:
                    join(rid, other)
                    evidence.append({"kind": "near", "record_ids": [other, rid]})
            token_sets[rid] = tokens
            token_representatives[signature] = rid
            for token in prefix:
                postings[token].append(rid)
    return {i: root(i) for i in sorted(ids)}, evidence


def leakage_groups(records: list[dict]) -> dict[str, str]:
    """Return stable connected-component IDs for known leakage relationships."""
    return _leakage_analysis(records)[0]


def _group_ids(ids, groups):
    result = defaultdict(list)
    for rid in sorted(ids):
        result[groups[rid]].append(rid)
    return dict(result)


def _shuffled(values, seed):
    values = sorted(values)
    random.Random(seed).shuffle(values)
    return values


def _partition_groups(ids, groups, seed, fraction):
    if not 0 < fraction < 1:
        raise ValueError("test fraction must be between zero and one")
    grouped = _group_ids(ids, groups)
    order = _shuffled(grouped, seed)
    if len(order) < 2:
        raise ValueError("At least two independent groups are required")
    target = max(1, round(len(ids) * fraction))
    test = []
    for key in order[:-1]:
        test.extend(grouped[key])
        if len(test) >= target:
            break
    return sorted(set(ids) - set(test)), sorted(test)


def _date(value):
    if not value:
        raise ValueError("missing date")
    return datetime.fromisoformat(str(value)).date()


def build_manifest(
    records: list[dict],
    method="city",
    seed=1729,
    *,
    test_fraction=0.2,
    cutoff=None,
    seeds=None,
    budgets=None,
):
    groups, evidence = _leakage_analysis(records)
    ids = sorted(groups)
    by_id = {r["record_id"]: r for r in records}
    cities = sorted({str(r.get("municipality_id") or "unknown") for r in records})
    folds = []
    seeds = list(seeds if seeds is not None else [seed, seed + 1, seed + 2])
    budgets = list(budgets if budgets is not None else [0, 10, 50, 100, 250, 500])
    if not ids:
        raise ValueError("Dataset is empty")
    if method == "city":
        for city in cities:
            test = [
                i
                for i in ids
                if str(by_id[i].get("municipality_id") or "unknown") == city
            ]
            test_groups = {groups[i] for i in test}
            train = [i for i in ids if groups[i] not in test_groups]
            excluded = [i for i in ids if i not in test and groups[i] in test_groups]
            folds.append(
                {
                    "held_out_municipality": city,
                    "train_record_ids": train,
                    "test_record_ids": test,
                    "excluded_overlap_record_ids": excluded,
                }
            )
    elif method == "random":
        if not 0 < test_fraction < 1 or len(ids) < 2:
            raise ValueError(
                "Random splits require two records and a valid test fraction"
            )
        order = _shuffled(ids, seed)
        n = min(len(ids) - 1, max(1, round(len(ids) * test_fraction)))
        folds.append(
            {
                "train_record_ids": sorted(order[n:]),
                "test_record_ids": sorted(order[:n]),
            }
        )
    elif method == "grouped-random":
        train, test = _partition_groups(ids, groups, seed, test_fraction)
        folds.append({"train_record_ids": train, "test_record_ids": test})
    elif method == "temporal":
        if not cutoff:
            raise ValueError("Temporal splits require a cutoff date")
        boundary = _date(cutoff)
        dates = {i: _date(by_id[i].get("issued_date")) for i in ids}
        test = [i for i in ids if dates[i] >= boundary]
        test_groups = {groups[i] for i in test}
        revised = {
            i
            for i in ids
            if dates[i] < boundary
            and by_id[i].get("source_updated_at")
            and _date(by_id[i]["source_updated_at"]) >= boundary
        }
        train = [
            i
            for i in ids
            if dates[i] < boundary and groups[i] not in test_groups and i not in revised
        ]
        excluded = [i for i in ids if dates[i] < boundary and groups[i] in test_groups]
        if not train or not test:
            raise ValueError(
                "Temporal split requires nonempty training and test partitions"
            )
        folds.append(
            {
                "train_record_ids": train,
                "test_record_ids": test,
                "excluded_overlap_record_ids": excluded,
                "excluded_future_revision_record_ids": sorted(revised),
                "unverified_revision_date_record_ids": [
                    i for i in train if not by_id[i].get("source_updated_at")
                ],
            }
        )
    elif method == "adaptation":
        if (
            not seeds
            or len(set(seeds)) != len(seeds)
            or not budgets
            or any(b < 0 for b in budgets)
        ):
            raise ValueError(
                "Adaptation requires distinct seeds and nonnegative budgets"
            )
        for city in cities:
            target = [
                i
                for i in ids
                if str(by_id[i].get("municipality_id") or "unknown") == city
            ]
            target_groups = {groups[i] for i in target}
            source = [i for i in ids if groups[i] not in target_groups]
            # Freeze the target test groups across every budget and sampling seed.
            if len({groups[i] for i in target}) < 2:
                for sample_seed in seeds:
                    for budget in budgets:
                        folds.append(
                            {
                                "held_out_municipality": city,
                                "sampling_seed": sample_seed,
                                "adaptation_budget": budget,
                                "unavailable": "Fewer than two independent target groups",
                            }
                        )
                continue
            pool, test = _partition_groups(target, groups, seed, test_fraction)
            grouped = _group_ids(pool, groups)
            for sample_seed in seeds:
                order = _shuffled(grouped, sample_seed)
                # Subset sum preserves whole groups and exact requested label counts.
                choices = {0: []}
                limit = max(budgets)
                for key in order:
                    if all(budget in choices for budget in budgets):
                        break
                    for count, chosen in list(choices.items()):
                        size = count + len(grouped[key])
                        if size <= limit and size not in choices:
                            choices[size] = [*chosen, key]
                for budget in budgets:
                    selected = choices.get(budget)
                    fold = {
                        "held_out_municipality": city,
                        "sampling_seed": sample_seed,
                        "adaptation_budget": budget,
                        "test_record_ids": test,
                    }
                    if selected is None or not source:
                        fold["unavailable"] = (
                            "Insufficient independent source or adaptation records"
                        )
                    else:
                        adaptation = sorted(i for key in selected for i in grouped[key])
                        fold["adaptation_record_ids"] = adaptation
                        fold["train_record_ids"] = sorted(source + adaptation)
                    folds.append(fold)
    else:
        raise ValueError(f"Unknown split method: {method}")
    for fold in folds:
        if not fold.get("unavailable"):
            train_groups = {groups[i] for i in fold["train_record_ids"]}
            test_groups = {groups[i] for i in fold["test_record_ids"]}
            fold["overlapping_group_count"] = len(train_groups & test_groups)
    return {
        "schema_version": 1,
        "method": method,
        "seed": seed,
        "dataset_sha256": fingerprint(records),
        "record_ids": ids,
        "grouping_rules": GROUPING_RULES,
        "leakage_groups": groups,
        "leakage_evidence": evidence,
        "parameters": {
            "test_fraction": test_fraction,
            "cutoff": cutoff,
            "sampling_seeds": seeds if method == "adaptation" else [],
            "budgets": budgets if method == "adaptation" else [],
        },
        "comparison": "optimistic record-level baseline"
        if method == "random"
        else "group-aware",
        "folds": folds,
    }


def write_immutable(path, document):
    data = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write(data)
    except FileExistsError:
        if path.read_text(encoding="utf-8") != data:
            raise ValueError(
                f"Refusing to overwrite existing manifest: {path}"
            ) from None
