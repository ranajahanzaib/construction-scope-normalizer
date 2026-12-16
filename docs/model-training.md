# Model training

The `train` command fits a single-label TF-IDF and logistic regression pipeline using approved human annotations. It writes a Joblib artifact and a JSON metadata file beside it. The classifier uses word unigrams and bigrams, balanced class weights and a fixed random seed of 1729. The vocabulary is fitted on the supplied training descriptions.

## Prepare and train

1. Ingest the required sources and review records in the local review studio.
2. Export approved annotations joined to the local permit descriptions.
3. Inspect the export for missing descriptions, duplicate record IDs, class support and city coverage. At least two examples with scope IDs and descriptions are required, and the classifier needs at least two distinct classes.

```sh
make annotations-export
make train-baselines ANNOTATIONS=datasets/annotations/approved.jsonl
```

For a different artifact path, use `OUTPUT=path/to/model.joblib` with the training target. The metadata records the taxonomy version, number of examples, seed, Python version and training timestamp. The default artifact location is `models/artifacts/tfidf-logreg.joblib`. Load Joblib files only from trusted sources because deserialization can execute code.

The trainer filters for `annotation_status=approved` and rejects files containing a `weak_label` field. Municipal classifications and heuristic outputs are not accepted as ground truth. The current export can contain multiple approved history entries for a record. Resolve duplicates and conflicting reviews before training.

## Evaluate

```sh
make evaluate-cross-city ANNOTATIONS=datasets/annotations/approved.jsonl
```

Evaluation fits a fresh pipeline for each held-out municipality and excludes linked leakage groups from training. See [split protocols](split-protocols.md) for grouping rules and limitations. Folds with insufficient training classes are reported as unavailable. Inspect fold-level support and results before interpreting aggregate scores. See [cross-city evaluation](cross-city-evaluation.md) for leakage precautions.

The saved baseline is a research artifact. It is not automatically served by the Python or Rust classification endpoints. Record the data snapshot, split manifest, environment and evaluation results in a [model card](model-cards/classifier-template.md) before sharing an artifact.

The saved baseline can be exported with the [ONNX bundle pipeline](onnx-export.md).

## Train and compare model families

`train-family` trains on one fold of an immutable split manifest and evaluates only on that fold's test records. All families use the same approved annotation file, taxonomy, fold and task list. Generate the manifest from the exact file used for training; changing any row requires a new manifest.

```sh
uv run scopeatlas splits datasets/annotations/approved.jsonl --method city --output datasets/splits/city.json
uv run scopeatlas train-family datasets/annotations/approved.jsonl datasets/splits/city.json --family word --fold 0 --output models/artifacts/word.joblib
uv run scopeatlas train-family datasets/annotations/approved.jsonl datasets/splits/city.json --family character --fold 0 --output models/artifacts/character.joblib
uv run scopeatlas train-family datasets/annotations/approved.jsonl datasets/splits/city.json --family svm --fold 0 --output models/artifacts/svm.joblib
uv run scopeatlas compare-families models/artifacts/word.json models/artifacts/character.json models/artifacts/svm.json
```

`word` and `character` use TF-IDF with independent balanced logistic heads. `svm` uses word TF-IDF and linear SVM heads. `lightgbm` uses frozen sentence embeddings, text statistics and counts of construction entities, including actions and components. `sentence` trains classification heads on frozen embeddings and stores normalized class prototypes and training examples for similarity retrieval. `hybrid` trains a stacking head on group held-out predictions from word and semantic heads, rule indicators and entity counts; the base heads are then refitted on the training partition. No family uses municipal metadata by default.

The last three families require a local Sentence Transformer directory. Choose a model whose license permits the intended use and keep its files available at the same path for inference. The encoder is loaded on CPU without downloading files; the artifact records and checks the directory hash. Install the optional dependencies first:

```sh
uv sync --extra export --extra sentence-export
uv run scopeatlas train-family datasets/annotations/approved.jsonl datasets/splits/city.json --family lightgbm --encoder /path/to/encoder --output models/artifacts/lightgbm.joblib
uv run scopeatlas train-family datasets/annotations/approved.jsonl datasets/splits/city.json --family sentence --encoder /path/to/encoder --output models/artifacts/sentence.joblib
uv run scopeatlas train-family datasets/annotations/approved.jsonl datasets/splits/city.json --family hybrid --encoder /path/to/encoder --output models/artifacts/hybrid.joblib
uv run scopeatlas compare-families models/artifacts/word.json models/artifacts/lightgbm.json models/artifacts/sentence.json models/artifacts/hybrid.json
uv run scopeatlas predict-family models/artifacts/sentence.joblib input.jsonl --output predictions.jsonl --neighbors 3
```

The default tasks are `scope`, `lifecycle`, `trades`, and `building_use`. Select a subset with `--tasks scope trades` when the other dimensions have not been annotated. Scope and trades use independent multi-label heads; lifecycle and building use use the highest scoring label. Scope predictions include parent groups and flag conflicts with the lifecycle prediction. Scores are independent binary scores; SVM scores are sigmoid transformed margins and are not calibrated probabilities. The fixed `--threshold` applies to multi-label predictions. Do not choose thresholds or models using the final test fold. Use a separate validation partition for tuning and repeat across folds for city comparisons.

Reports beside each artifact record the dataset and manifest hashes, fold, taxonomy, seed, encoder hash, task support and held-out metrics. Comparison rejects reports from different splits or task settings. Tasks require at least two labeled training records and one observed label; hybrid training also requires two independent leakage groups. Missing task labels are excluded from that task's evaluation. Similarity retrieval returns training descriptions and IDs, so treat artifacts as sensitive data. Load Joblib artifacts only from trusted sources.

## Annotation fields

Use approved, current taxonomy annotations with `record_id`, `municipality_id`, `description`, `taxonomy_version` and `annotation_status`. Scope uses `primary_scope` (or `scope_id`) and `secondary_scopes`; trades uses the `trades` list. `construction_lifecycle` and `building_use` are optional explicit labels from the taxonomy. A missing or null value means unannotated; an empty trades list means the reviewer found no applicable trades. The review API and local studio accept the additional dimensions. Managed reviewers must agree on these fields or adjudicate the disagreement. Exclude locked gold exports and weak labels from training.
