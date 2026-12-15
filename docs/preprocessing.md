# Preprocessing and source offsets

The Python pipeline preserves `original_description` and creates a normalized `processed_description`. Ingestion and the `preprocess` command also attach `normalization` metadata with a version, character offsets, source segments, negation ranges and removed spans.

```sh
uv run scopeatlas preprocess datasets/processed/austin-construction-permits.jsonl
```

## Normalization rules

The normalizer applies Unicode normalization, lowercasing and whitespace cleanup. It expands common construction abbreviations when nearby text provides context. Examples include `ELEC`, `PLBG`, `MECH`, `SFR`, `ADU` and `ALT` in a construction phrase. Numeric `SF` is expanded to square feet. Ambiguous uses such as `ALT route` and `SF zoning` remain unchanged.

Known spelling and OCR variants are corrected through a small dictionary. Labeled permit identifiers, recognizable street-address fragments, selected boilerplate and adjacent repeated phrases are removed. Email and phone patterns are replaced with markers. These rules cannot recognize every spelling error, identifier, address or personal detail. Review original and processed text before sharing data.

## Offset contract

Each entry in `normalization.offsets` is a pair of Python string indices into the original description. The list has one entry per character in the processed description. End indices are exclusive. An expanded word can map to the entire abbreviation, and a composed Unicode character can map to multiple source characters. Removed text is recorded separately.

```python
from scopeatlas.preprocessing import normalize_with_offsets, original_span

source = "New ELEC work"
result = normalize_with_offsets(source)
start = result["text"].index("electrical")
a, b = original_span(result["offsets"], start, start + len("electrical"))
assert source[a:b] == "ELEC"
```

Use `original_span` to map a nonempty normalized range to its enclosing source span. A range crossing removed text can include that text in the original span. Browser clients using UTF-16 indices must convert Python character indices before highlighting text containing supplementary Unicode characters.

## Scope and negation

Source segments split on semicolons, newlines, selected sentence boundaries and action conjunctions. Negation ranges cover recognized cues through the end of their segment. The Python rule classifier returns source-aligned `evidence_spans` with a negation flag and excludes negated matches from scope selection. Multiple affirmative scopes remain available as separate candidates. Weak labeling also excludes negated keyword matches and conservatively skips municipal crosswalk votes when a negation is present.

The segmentation and negation rules are heuristics. Complex clauses, implicit exclusions and unusual abbreviations need human review. The Rust rules service has independent matching behavior and does not provide these offsets.

## Entity candidates

Entity extraction operates on the original request text. It returns candidate spans for construction terminology and measurements with source offsets, normalized values where applicable, and context flags. Check `description[start_char:end_char]` before highlighting. See [entity extraction](entity-extraction.md) for details.
