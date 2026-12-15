# Calibration and evaluation

The existing `scopeatlas evaluate` command reports city-held-out classification
metrics and raw probability calibration diagnostics for the TF-IDF baseline.
For fixed predictions from another model, use `evaluate-predictions`.

## Input

Supply JSONL or Parquet with one record per example. Each record needs a unique
`record_id`, a `split` of `train`, `validation` or `test`, and `true_labels`
(a list of scope IDs). A single `scope_id` is also accepted. Use approved
human labels for research evaluation. Include `municipality_id`, `text` and
`project_group_id` when available.

Validation and test records need a `probabilities` object with exactly the
training classes as keys and finite probabilities summing to one. These are
single-label probabilities. Optional `predicted_labels` supplies multi-label
predictions for classification metrics. Calibration uses only single-label
examples. Labels outside the training class set and explicitly unfamiliar
examples are excluded from classification metrics and counted separately.

Optional fields include

- `embedding` with a finite nonzero vector from the same frozen encoder for
  training and query examples. Class centroids and nearest-neighbor distances
  use cosine similarity.
- `ensemble_probabilities` with a list of probability objects for voting
  disagreement.
- `is_ood` with a Boolean ground-truth novelty label for AUROC, AUPRC and
  false-positive rate at 95% recall by default. Set `--ood-recall` to change it.
- `conflicting_evidence` with a Boolean flag.
- `true_entities` and `predicted_entities` with lists of objects containing
  `type`, `start_char`, `end_char` and optionally `normalized_value` and
  `normalized_unit`. Offsets refer to the same source text.

Example input

```json
{"record_id":"t1","split":"train","municipality_id":"a","text":"roof shingles","true_labels":["envelope.roofing"]}
{"record_id":"t2","split":"train","municipality_id":"a","text":"solar panels","true_labels":["energy.solar"]}
{"record_id":"v1","split":"validation","municipality_id":"b","text":"roof membrane","true_labels":["envelope.roofing"],"probabilities":{"envelope.roofing":0.8,"energy.solar":0.2}}
{"record_id":"v2","split":"validation","municipality_id":"b","text":"solar inverter","true_labels":["energy.solar"],"probabilities":{"envelope.roofing":0.2,"energy.solar":0.8}}
{"record_id":"e1","split":"test","municipality_id":"c","text":"replace roof tiles","true_labels":["envelope.roofing"],"probabilities":{"envelope.roofing":0.7,"energy.solar":0.3},"project_group_id":"p1"}
{"record_id":"e2","split":"test","municipality_id":"c","text":"install solar arrays","true_labels":["energy.solar"],"probabilities":{"envelope.roofing":0.3,"energy.solar":0.7},"project_group_id":"p2"}
```

```sh
uv run scopeatlas evaluate-predictions predictions.jsonl --held-out-city c \
  --calibration temperature --plot-dir reports/plots --output reports/evaluation.json
```

## Protocol

Training labels define the class set, vocabulary and embedding references.
Temperature scaling, one-vs-rest sigmoid and isotonic calibration fit only on
validation predictions. Sigmoid and isotonic require positive and negative
validation examples for each class. `--calibration none` preserves the raw
probabilities. The evaluator rejects detected cross-partition leakage groups.
`--held-out-city` additionally requires that city to occur only in the test
partition. Verify the upstream model and feature extraction used only the
appropriate training data. The evaluator cannot establish how supplied
predictions were produced.

The report includes per-class and hierarchical metrics, confusion matrices
where applicable, multi-label metrics, raw and calibrated ECE, multiclass
Brier score, NLL, reliability bins and risk-coverage points. Optional SVG
plots visualize the calibration diagnostics. Entity metrics include exact and
one-to-one relaxed span matching at IoU 0.5. Quantity and unit accuracy are
conditional on matched spans with a reference quantity.

Novelty signals include normalized entropy, margin uncertainty, unsupported
training-vocabulary terms, cosine distances and ensemble vote disagreement.
Missing signals are unavailable. The FPR threshold is a test-set diagnostic,
not a deployment threshold. Set policy thresholds using validation data.

## Abstention and uncertainty

`--policy policy.json` accepts any of the following thresholds. Defaults are
illustrative and should be validated for the intended population.

```json
{"min_tokens":3,"confidence":0.8,"ambiguity_margin":0.15,"unfamiliar_terms":0.7,"embedding_distance":0.5,"nearest_distance":0.7,"entropy":0.9,"disagreement":0.5}
```

Decisions distinguish insufficient descriptions, conflicting evidence, possible
out-of-taxonomy activity, unfamiliar terminology, ambiguity, human review and
confident classification. The report includes coverage and risk for accepted
single-label examples.

Grouped bootstrap intervals resample whole groups using `--group-field`,
`--bootstrap-repeats` and `--seed`. The default project group is scoped to
its municipality. Missing groups or fewer than two groups make the interval
unavailable. Use a grouping unit appropriate for the research design.

Pass `--evaluation-role in-domain` when producing the in-domain report, then
pass `--in-domain-report` when evaluating the held-out city to calculate the
in-domain minus held-out macro F1 gap. The held-out role is inferred from
`--held-out-city`. Reports must share the protocol identifier, taxonomy version,
class set and calibration method. Use `--protocol` to identify comparable evaluation
designs and verify their sampling and label definitions before interpreting
the gap.
