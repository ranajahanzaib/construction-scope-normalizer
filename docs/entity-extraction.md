# Construction entity extraction

The Python classifier returns unreviewed entity candidates from the original
request text. The extractor combines measurement patterns with a versioned
[construction dictionary](../pipelines/scopeatlas/construction_entities.json)
and can optionally use a trained token tagger.

## Candidate types

- Construction actions, building components, materials and equipment
- Building stories, residential units and rooms
- Building uses and trades
- Area, power, electrical current, money, quantity and length

Numeric story, unit and room phrases retain their count and normalized unit.
Measurement values are normalized to square metres, metres, kilowatts,
amperes or USD where applicable. Generic quantity matches are replaced by
more specific counted entities when their spans overlap. A measurement and
a component can coexist, such as “6 windows” and “windows”.

Every candidate includes its original text, Python character offsets with
an exclusive end, extraction method and `candidate_unreviewed` status.
Negation, existing/proposed/conditional context and uncertainty are derived
from nearby cues and source segments. These rules can miss complex clauses.
Review the original span and surrounding text before treating a candidate as
a fact. See [preprocessing](preprocessing.md) for offset and privacy limits.

## Dictionary and conflict resolution

The dictionary contains phrases and variants for each construction type.
Longest phrases are matched first. Ambiguous entries use a stable type order,
with explicit contractor, trade or crew cues favoring a trade reading.
Counted phrases take priority over overlapping lexical candidates. Remaining
lexical conflicts prefer the longer span, then the dictionary on a tie.
Measurements are resolved independently from lexical candidates.

The dictionary version is included in dictionary results. Edit the dictionary
and increment its version when changing terminology. Add regression examples
for ambiguous terms and source-specific phrasing.

## Optional token tagger

Train on source-aligned, nonoverlapping human entity spans. The input is JSONL
or Parquet with `text` and `entities`. Each entity has `type`, `start_char`
and `end_char`. Types must be one of the construction types above. Include
examples with no entities and use `annotation_status: approved` when a status
is supplied.

Example JSONL

```json
{"text":"Replace copper pipe","entities":[{"type":"material","start_char":8,"end_char":14},{"type":"building_component","start_char":15,"end_char":19}],"annotation_status":"approved"}
{"text":"Inspect property","entities":[],"annotation_status":"approved"}
```

```sh
uv run scopeatlas entities train annotations.jsonl --output models/artifacts/entities.joblib
uv run scopeatlas entities extract records.jsonl --model models/artifacts/entities.joblib --output entities.jsonl
uv run scopeatlas entities extract records.jsonl --output dictionary-entities.jsonl
```

Extraction accepts `text`, `original_description`, `description` or
`processed_description` in that order. Offsets refer to the chosen field.
The optional tagger uses token features and a logistic classifier with
constrained BIO decoding. Its token score is an uncalibrated mean of token
probabilities. `--min-confidence` controls which model spans enter the
hybrid resolver and defaults to 0.75. Dictionary candidates remain available
when no model is supplied.

Load only trusted local joblib artifacts. They can execute code when loaded.
Evaluate the tagger on separate, group-aware held-out annotations using the
[entity metrics](evaluation.md) before using its predictions for research.
No trained model or measured extraction quality is included.
