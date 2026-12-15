"""Construction text normalization with source character offsets."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

Span = tuple[int, int]

_CONTEXT = re.compile(
    r"\b(?:permit|work|construction|construct|build|building|renovation|renovate|"
    r"remodel|alteration|alter|repair|replace|replacement|install|installation|"
    r"new|convert|conversion|residential|residence|dwelling|plumbing|electrical|"
    r"mechanical|hvac|demolition|addition|system|service|panel|existing|detached|"
    r"kitchen|bathroom|roof|wiring|elec|plbg|mech|sfr|adu)\b"
)
_ABBREVIATIONS = {
    "alt": "alteration",
    "elec": "electrical",
    "plbg": "plumbing",
    "mech": "mechanical",
    "sfr": "single family residence",
    "adu": "accessory dwelling unit",
}
_NOISE = {
    "electrcial": "electrical",
    "e1ectrical": "electrical",
    "plubming": "plumbing",
    "pluming": "plumbing",
    "rennovate": "renovate",
    "rennovation": "renovation",
    "replacment": "replacement",
}
_BOILERPLATE = (
    r"\b(?:scope of work|work description|description of work)\s*:",
    r"\b(?:see plans for details|per approved plans)\b",
)
_IDENTIFIER = (
    r"\b(?:permit|application|case)\s*(?:number|no\.?|#|id)\s*[:#-]?\s*"
    r"(?=[a-z0-9-]*\d)[a-z0-9]+(?:-[a-z0-9]+)*\b"
)
_ADDRESS = (
    r"\b\d{1,6}\s+(?:[a-z0-9]+\s+){0,3}"
    r"(?:street|st|avenue|ave|road|rd|drive|dr|boulevard|blvd|lane|ln|court|ct)\b\.?"
)
_SEPARATOR = re.compile(
    r"[;\n]+|[,!.?]\s+(?=(?:install|replace|repair|remove|demolish|build|"
    r"construct|convert|new|no|not|without|exclude|excluding|do not)\b)|"
    r"\bbut\s+|\band\s+(?=(?:install|replace|repair|remove|demolish|build|"
    r"construct|convert|no|not|without|exclude|excluding|do not)\b)",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"(?<!\w)w/o(?!\w)|\b(?:no(?!\.?\s*[:#-]?\s*\d)|not|without|exclude|excluding|omit)\b",
    re.IGNORECASE,
)
_EMAIL = r"\b[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}\b"
_PHONE = r"(?<!\w)(?:\+?1[ .-]?)?(?:\(?\d{3}\)?[ .-]?)\d{3}[ .-]?\d{4}(?!\w)"


def original_span(offsets: list[Span], start: int, end: int) -> Span:
    """Map a nonempty normalized range to its enclosing original range."""
    if not 0 <= start < end <= len(offsets):
        raise ValueError("normalized span is outside the offset map")
    selected = offsets[start:end]
    return min(a for a, _ in selected), max(b for _, b in selected)


def _segments(text: str) -> tuple[list[dict], list[Span]]:
    segments, negations = [], []
    start = 0
    for match in [*_SEPARATOR.finditer(text), None]:
        end = match.start() if match else len(text)
        left = start
        while left < end and text[left].isspace():
            left += 1
        while end > left and text[end - 1].isspace():
            end -= 1
        if left < end:
            negative = _NEGATION.search(text, left, end)
            if negative:
                negations.append((negative.start(), end))
            segments.append(
                {"start_char": left, "end_char": end, "negated": bool(negative)}
            )
        if match:
            start = match.end()
    return segments, negations


def normalize_with_offsets(text: str | None) -> dict[str, Any]:
    original = text or ""
    chars: list[str] = []
    offsets: list[Span] = []
    # Normalize combining sequences together so composed characters retain their source span.
    i = 0
    while i < len(original):
        end = i + 1
        while end < len(original) and unicodedata.combining(original[end]):
            end += 1
        value = unicodedata.normalize("NFKC", original[i:end]).lower()
        chars.extend(value)
        offsets.extend([(i, end)] * len(value))
        i = end
    value = "".join(chars)
    removed = []

    def substitute(
        pattern: str,
        replacement,
        *,
        removal: bool = False,
        keep_group: int | None = None,
    ):
        nonlocal value, offsets
        parts, mapped = [], []
        cursor = 0
        for match in re.finditer(pattern, value, re.IGNORECASE):
            start, end = match.span()
            new = replacement(match) if callable(replacement) else replacement
            if new is None:
                continue
            parts.append(value[cursor:start])
            mapped.extend(offsets[cursor:start])
            span = original_span(offsets, start, end)
            if removal:
                removed.append({"start_char": span[0], "end_char": span[1]})
            parts.append(new)
            if keep_group:
                mapped.extend(offsets[match.start(keep_group) : match.end(keep_group)])
                if match.end(keep_group) < end:
                    tail = original_span(offsets, match.end(keep_group), end)
                    removed.append({"start_char": tail[0], "end_char": tail[1]})
            else:
                mapped.extend([span] * len(new))
            cursor = end
        parts.append(value[cursor:])
        mapped.extend(offsets[cursor:])
        value, offsets = "".join(parts), mapped

    substitute(_EMAIL, "redacted_email", removal=True)
    substitute(_PHONE, "redacted_phone", removal=True)
    for pattern in (*_BOILERPLATE, _IDENTIFIER, _ADDRESS):
        substitute(pattern, " ", removal=True)
    # Collapse repeated adjacent clauses or phrases while preserving the first occurrence.
    substitute(r"\b([\w]+(?:\s+[\w]+){0,5})\s+\1\b", lambda m: m.group(1), keep_group=1)
    substitute(r"(?<!\w)w/o(?!\w)", "without")
    substitute(r"(?<!\w)w/(?!\w)", "with")
    substitute(r"(?<!\w)(?:approx|aprx)\.?(?=\s|$)", "approximately")
    substitute(r"\bhvac\b", "heating ventilation air conditioning")
    substitute(r"\breroof\b", "re-roof")
    substitute(
        r"\b(?:" + "|".join(_NOISE) + r")\b", lambda m: _NOISE[m.group().lower()]
    )

    def expand(match):
        token = match.group().lower()
        nearby = (
            value[max(0, match.start() - 45) : match.start()]
            + " "
            + value[match.end() : match.end() + 45]
        )
        if token == "alt" and re.match(
            r"\s+(?:route|option|alternative|text)\b", value[match.end() :]
        ):
            return None
        if token == "alt" and re.match(r"\s+(?:of|to)\b", value[match.end() :]):
            return _ABBREVIATIONS[token]
        # A lone abbreviation is not sufficient context.
        return _ABBREVIATIONS[token] if _CONTEXT.search(nearby) else None

    substitute(r"\b(?:" + "|".join(_ABBREVIATIONS) + r")\b", expand)
    substitute(r"(?<=\d)\s+sf\b|\bsf(?=\s+\d)", " square feet")
    substitute(r"[^\w.#+/-]+", " ")
    substitute(r"\s+", " ")
    # Strip whitespace without losing alignment.
    left = len(value) - len(value.lstrip())
    right = len(value.rstrip())
    value, offsets = value[left:right], offsets[left:right]
    segments, negations = _segments(original)
    return {
        "version": "1.0.0",
        "text": value,
        "offsets": offsets,
        "segments": segments,
        "negations": negations,
        "removed": removed,
    }


def normalize_text(text: str | None) -> str:
    return normalize_with_offsets(text)["text"]


def is_negated(span: Span, negations: list[Span]) -> bool:
    return any(start < span[1] and span[0] < end for start, end in negations)
