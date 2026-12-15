"""Construction terminology candidates and source-aligned context."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .preprocessing import is_negated, normalize_with_offsets

DICTIONARY = Path(__file__).with_name("construction_entities.json")
ENTITY_TYPES = (
    "construction_action",
    "building_component",
    "material",
    "equipment",
    "building_story",
    "residential_unit",
    "room",
    "building_use",
    "trade",
)


@lru_cache(maxsize=1)
def _dictionary():
    data = json.loads(DICTIONARY.read_text())
    if set(data["terms"]) != set(ENTITY_TYPES):
        raise ValueError("Construction dictionary types do not match the entity schema")
    lookup = {}
    for kind, terms in data["terms"].items():
        for term in terms:
            lookup.setdefault(term.lower(), []).append(kind)
    pattern = re.compile(
        r"(?<!\w)(?:"
        + "|".join(
            re.escape(term) for term in sorted(lookup, key=lambda t: (-len(t), t))
        )
        + r")(?!\w)",
        re.IGNORECASE,
    )
    return data["version"], lookup, pattern


_NUMBER_WORDS = dict(
    zip(
        [
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
            "thirteen",
            "fourteen",
            "fifteen",
            "sixteen",
            "seventeen",
            "eighteen",
            "nineteen",
            "twenty",
        ],
        range(1, 21),
        strict=True,
    )
)
_COUNTS = re.compile(
    r"\b(?P<number>\d+|" + "|".join(_NUMBER_WORDS) + r")\s+"
    r"(?P<unit>stories|story|storeys|storey|floors?|(?:dwelling|residential)\s+units?|apartments?|"
    r"bedrooms?|bathrooms?|(?:living|laundry|conference)\s+rooms?|rooms?)\b",
    re.IGNORECASE,
)


def _count_kind(unit):
    unit = unit.lower()
    if unit in {"stories", "story", "storeys", "storey", "floor", "floors"}:
        return "building_story"
    if "unit" in unit or "apartment" in unit:
        return "residential_unit"
    return "room"


def _candidate(text, start, end, kind, method, **extra):
    return {
        "type": kind,
        "text": text[start:end],
        "start_char": start,
        "end_char": end,
        "extraction_method": method,
        "status": "candidate_unreviewed",
        **extra,
    }


def dictionary_candidates(text):
    version, lookup, pattern = _dictionary()
    result = []
    for match in pattern.finditer(text):
        kinds = lookup.get(match.group().lower())
        if not kinds:
            continue
        # Prefer an explicit trade reading when a contractor or trade cue follows.
        after = text[match.end() : match.end() + 20]
        if "trade" in kinds and re.match(
            r"\s+(?:contractor|trade|crew)\b", after, re.IGNORECASE
        ):
            kind = "trade"
        else:
            kind = min(kinds, key=ENTITY_TYPES.index)
        result.append(
            _candidate(
                text,
                *match.span(),
                kind,
                "construction_dictionary",
                dictionary_version=version,
            )
        )
    for match in _COUNTS.finditer(text):
        raw = match["number"].lower()
        value = _NUMBER_WORDS[raw] if raw in _NUMBER_WORDS else int(raw)
        kind = _count_kind(match["unit"])
        result.append(
            _candidate(
                text,
                *match.span(),
                kind,
                "dictionary_count",
                dictionary_version=version,
                parsed_value=value,
                original_unit=match["unit"].lower(),
                normalized_value=value,
                normalized_unit=kind,
            )
        )
    return result


def _overlap(a, b):
    return a["start_char"] < b["end_char"] and b["start_char"] < a["end_char"]


def resolve_candidates(measurements, lexical):
    """Resolve lexical conflicts while retaining independent measurement evidence."""
    priority = {
        "dictionary_count": 0,
        "construction_dictionary": 1,
        "token_classifier": 2,
    }
    ordered = sorted(
        lexical,
        key=lambda e: (
            0 if e["extraction_method"] == "dictionary_count" else 1,
            -(e["end_char"] - e["start_char"]),
            priority[e["extraction_method"]],
            e["start_char"],
            e["type"],
        ),
    )
    selected = []
    for item in ordered:
        if not any(_overlap(item, other) for other in selected):
            selected.append(item)
    # A typed count replaces the generic quantity covering the same span.
    measurements = [
        e
        for e in measurements
        if e["type"] != "quantity"
        or not any(
            x["extraction_method"] == "dictionary_count" and _overlap(e, x)
            for x in selected
        )
    ]
    return sorted(
        [*measurements, *selected],
        key=lambda e: (e["start_char"], e["end_char"], e["type"]),
    )


def add_context(text, candidates):
    normalized = normalize_with_offsets(text)
    cues = re.compile(
        r"\b(existing|existingly|proposed|new|future|if|conditional|possible|possibly|may|approx(?:imately)?)\b",
        re.IGNORECASE,
    )
    for item in candidates:
        start, end = item["start_char"], item["end_char"]
        segment = next(
            (
                s
                for s in normalized["segments"]
                if s["start_char"] <= start < s["end_char"]
            ),
            None,
        )
        before = text[segment["start_char"] if segment else 0 : start]
        boundaries = list(re.finditer(r"[.!?]\s+(?=[A-Z])", before))
        if boundaries:
            before = before[boundaries[-1].end() :]
        matches = [m.group().lower() for m in cues.finditer(before)]
        condition = "proposed"
        for cue in matches:
            if cue in ("existing", "existingly"):
                condition = "existing"
            elif cue in ("proposed", "new", "future"):
                condition = "proposed"
            elif cue in ("if", "conditional", "may"):
                condition = "conditional"
        if any(cue in ("if", "conditional", "may") for cue in matches):
            condition = "conditional"
        after = text[end : segment["end_char"] if segment else len(text)]
        if re.match(
            r"\s+(?:if|where|as)\s+(?:needed|required|necessary|applicable)\b",
            after,
            re.IGNORECASE,
        ):
            condition = "conditional"
        item["negated"] = is_negated((start, end), normalized["negations"])
        if re.match(
            r"\s+(?:(?:is|are)\s+)?(?:excluded|not\s+included)\b", after, re.IGNORECASE
        ):
            item["negated"] = True
        item["condition"] = condition
        item["uncertain"] = any(
            c in ("possible", "possibly", "may", "approx", "approximately")
            for c in matches
        )
    return candidates


def extract_construction_entities(
    text, measurements, token_model=None, min_confidence=0.75
):
    if not 0 <= min_confidence <= 1:
        raise ValueError("Token confidence threshold must be in [0, 1]")
    lexical = dictionary_candidates(text)
    if token_model is not None:
        lexical.extend(token_model.predict(text, min_confidence=min_confidence))
    return add_context(text, resolve_candidates(measurements, lexical))
