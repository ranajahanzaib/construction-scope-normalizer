# Evaluation splits and leakage checks

Create manifests from a fixed JSONL or Parquet snapshot with unique string
`record_id` values. The manifest includes the dataset SHA-256, seed, parameters,
record IDs, connected leakage groups, relationship evidence and fold membership.
The hash covers all record fields in record-ID order. A manifest can be written
again with identical contents, but the command refuses to replace a different
file. Use a new output path for each experiment.

```sh
uv run scopeatlas splits approved.jsonl --method city --output datasets/splits/city.json
uv run scopeatlas splits approved.jsonl --method random --output datasets/splits/random.json
uv run scopeatlas splits approved.jsonl --method grouped-random --output datasets/splits/grouped.json
uv run scopeatlas splits approved.jsonl --method temporal --cutoff 2024-01-01 --output datasets/splits/temporal.json
uv run scopeatlas splits approved.jsonl --method adaptation --sampling-seeds 11 22 33 --output datasets/splits/adaptation.json
uv run scopeatlas split-evaluate approved.jsonl datasets/splits/city.json --features description
uv run scopeatlas split-evaluate approved.jsonl datasets/splits/adaptation.json --output datasets/splits/curves.json
```

## Partition rules

- **City** holds out each municipality. Training records connected to any
  held-out record are excluded, including links across municipalities.
- **Random** is an optimistic record-level comparison. Its manifest reports
  overlapping group counts. **Grouped-random** keeps connected groups together.
  Both accept `--test-fraction` and `--seed`.
- **Temporal** trains before the cutoff and tests on or after it using the
  issued calendar date. Training records linked to test records or updated on
  or after the cutoff are excluded. Records without a source update date are
  listed as unverified. Use a historical snapshot to establish what was
  actually available at the cutoff.
- **Adaptation** holds out a fixed group-aware target-city test partition,
  then samples whole groups from the remaining target records for each
  requested label budget and seed. Source training excludes all groups linked
  to the target city. Default budgets are 0, 10, 50, 100, 250 and 500.
  Unattainable exact budgets are marked unavailable. The test set stays fixed
  across seeds and budgets.

Groups combine exact normalized descriptions, token-set Jaccard similarity
of at least 0.85 for descriptions with at least four distinct tokens,
municipality-scoped numeric templates, and project links. Project IDs are
scoped to a municipality unless `global_project_group_id` is supplied.
Ingestion preserves links when a source explicitly configures
`project_group_field` or `global_project_group_field`. No project links are
inferred from permit IDs. Connected links are transitive. Evidence records
identify the matching record pairs and relationship types.

These heuristics can miss paraphrases, templates and unlinked revisions, or
group unrelated records. Review evidence and source identifiers before using
a split for scientific claims. Group detection uses the entire snapshot only
to keep related records apart. It does not fit model features.

## Evaluation and ablation

`split-evaluate` requires approved human single-scope labels in the current
taxonomy. It verifies the dataset hash and regenerates the split definition
before fitting. TF-IDF vocabulary, feature encoders and the classifier are
fitted separately on each training partition. No hyperparameter selection or
calibration is performed on test records. Reported metrics are accuracy and
macro F1, with mean and population standard deviation across available
adaptation seeds. Insufficient folds are reported as unavailable.

The description-only city evaluation is the primary benchmark. Secondary
feature sets include description plus entity counts, municipality IDs or
source permit/work categories. Municipality and source categories explicitly
use target-city metadata and can inflate comparisons. The `semantic` option
compares supplied `semantic_embedding` vectors from a frozen encoder against
classical text features. Provide `--embedding-model NAME` to record its
provenance. The encoder must be independent of the evaluation labels and test
data. Missing vectors or provenance make that comparison unavailable.

Use a separate grouped validation partition within training for future tuning,
calibration or threshold selection. Never select features or thresholds using
final test scores. No research results are included with the repository.
