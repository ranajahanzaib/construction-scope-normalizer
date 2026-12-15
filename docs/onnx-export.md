# ONNX model bundles

Export a trusted, local model into a new directory. The exporter runs the source and ONNX Runtime on the supplied samples before publishing the bundle. A failed conversion or parity check leaves no bundle at the output path.

## Install and export

```sh
uv sync --extra export --locked
# Sentence encoders also require the optional sentence dependencies.
uv sync --extra export --extra sentence-export --locked
```

Create a JSON configuration such as the following. The versions should identify the source model and taxonomy used for training.

```json
{
  "model_id": "permit-scope",
  "model_version": "2026-01",
  "taxonomy_version": "1.0",
  "input_kind": "text",
  "preprocessing": {"description": "Raw permit description"},
  "thresholds": {"abstain": 0.7},
  "atol": 0.0001,
  "rtol": 0.001
}
```

Supply a JSON list of representative inputs in `samples.json`. Include repeated words, accents, empty descriptions, long inputs and examples near decision boundaries where applicable. For numeric models, set `input_kind` to `float` and provide `feature_names` in training order. Each sample is then an array of finite numbers in that order.

```sh
uv run --extra export scopeatlas export-onnx \\
  --family classical --source models/artifacts/tfidf-logreg.joblib \\
  --config export-config.json --samples samples.json --output models/bundles/scope-v1
uv run --extra export scopeatlas verify-onnx models/bundles/scope-v1
uv run --extra export scopeatlas predict-onnx models/bundles/scope-v1 samples.json
```

The equivalent Make target accepts `FAMILY`, `SOURCE`, `CONFIG`, `SAMPLES` and `OUTPUT`. Optional `SOURCE_FORMAT` and `HEAD` are passed through to the exporter.

## Supported sources

- **Classical** accepts trusted Joblib scikit-learn classifiers using logistic regression, random forests, extra trees or histogram gradient boosting. Compatible pipelines are converted through the scikit-learn converter. The repository's TF-IDF baseline uses bundled Unicode normalization and exact sublinear term frequency handling. The normalization must run before the ONNX graph; `predict-onnx` does this automatically. Text graphs may use ONNX Runtime's Microsoft operators.
- **LightGBM** accepts a trusted Joblib `LGBMClassifier` or a native text model with `--source-format lightgbm-text`. Numeric features must match training order. Native models require `class_labels` in the configuration in probability-column order.
- **Sentence Transformer** accepts a materialized local model directory with a fast tokenizer. Use `--family sentence-transformer --source-format sentence-directory`. An optional `--head` accepts a trusted numeric scikit-learn classifier trained on the encoder's embeddings. The bundle includes the tokenizer and its padding and truncation settings. Export runs on CPU and does not download a model.

Only load Joblib artifacts from trusted sources. Deserialization can execute code. Source directories must contain regular files and no symbolic links. Keep the original model and any head in trusted storage.

## Bundle and verification

The versioned manifest records model and taxonomy versions, input order, class order, source SHA-256, parity tolerances and observed maximum absolute error. It also records SHA-256 checksums for the ONNX graphs, tokenizer when present, preprocessing metadata and thresholds. Thresholds are metadata for the caller to apply; prediction returns labels and probabilities without applying an abstention policy. The supplied preprocessing object documents upstream processing and is not executed automatically.

Checksums detect accidental changes. They do not authenticate the manifest. Distribute bundles through a trusted channel. Verification compares only the supplied samples and does not establish equivalence for every input. Recheck against a held-out evaluation set before deployment.

## Unsupported models and fallback

Custom tokenizers or operators, unsupported estimators, prompted or dimension-truncated sentence encoders, and models that fail parity must use their original inference path. Conversion errors leave the source untouched. A successful export records the source checksum and the head checksum when present. Keep source artifacts available in trusted storage.

Run the source fallback in its training environment with the original dependencies. The optional `--bundle` verifies the source and head checksums against an existing bundle before loading them.

```sh
uv run scopeatlas predict-source --family classical \\
  --source models/artifacts/tfidf-logreg.joblib --config export-config.json \\
  --samples samples.json --bundle models/bundles/scope-v1
```

Use the same `--source-format` and `--head` arguments as the export when applicable. Omit `--bundle` when conversion failed and no bundle exists. For a directory, the checksum is SHA-256 over sorted relative file names and their file hashes, using the same `source_hash` routine in `scopeatlas.onnx_export`.

The local prediction command is a verification and research utility. The existing HTTP services continue to use their documented rule paths.
