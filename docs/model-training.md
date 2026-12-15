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
