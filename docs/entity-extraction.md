# Entity extraction

The Python classifier calls `extract_entities` in `pipelines/scopeatlas/core.py` on the original request text. It returns candidate spans for area, power, electrical current, money, quantity and length. It does not identify construction actions, materials, equipment or building components.

Each result includes `text`, `start_char`, `end_char`, the parsed number, original unit, normalized value and unit, method and `candidate_unreviewed` status. Offsets are Python string indices into the exact input, with an exclusive end. For example, the area in `Replace 1,250 sq. ft. roof` is converted to square metres. Length is expressed in metres, power in kilowatts, current in amperes and money in USD. Counts retain a singular unit where possible.

```sh
uv run python -c 'from scopeatlas.core import extract_entities; print(extract_entities("Replace 1,250 sq. ft. roof"))'
```

The extractor also flags nearby negation, uncertainty and existing-condition cues. These checks are local text heuristics and can miss or misread context. A span is evidence for review, not a verified measurement. Check `description[start_char:end_char]` before highlighting. Normalized descriptions carry a source offset map in the preprocessing output. See [preprocessing](preprocessing.md) for the mapping contract.

Review the original span and surrounding clause before using a value. Avoid treating negated or existing measurements as proposed work. Overlapping generic length matches are suppressed when a more specific match covers them. Unsupported units and nonnumeric entities may be missed. See [preprocessing](preprocessing.md) for privacy limits.
