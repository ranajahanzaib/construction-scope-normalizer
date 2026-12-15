# Model registry

The local registry stores immutable model manifests and tracks one active model. It uses SQLite for registry state and references artifact files at their resolved paths. It does not load or serve artifacts. The PostgreSQL schema is separate from this local workflow.

## Register a candidate

Copy [the manifest template](../models/manifests/template.json) and replace every placeholder. Calculate the artifact SHA-256 with `shasum -a 256 path/to/artifact.joblib`. Use the source fingerprint from the split manifest and record the actual dataset and taxonomy versions. Record hyperparameters and calibration settings used in training. The template has no evaluation results and cannot be promoted as written.

Each evaluation result contains `split_type`, `metric`, `value` and a positive `n`. City-held-out results also require `held_out_municipality`. Use measured results only. The supported split methods are `city_held_out`, `leave-one-municipality-out`, `random`, `temporal`, `grouped` and `other`. Add `parent_model_id` to identify a previously registered ancestor.

```sh
uv run scopeatlas registry register path/to/manifest.json --artifact path/to/artifact.joblib
uv run scopeatlas registry list
uv run scopeatlas registry show MODEL_ID
uv run scopeatlas registry verify MODEL_ID
```

Registration verifies the checksum and rejects duplicate model IDs or family/version pairs. A candidate remains inactive until explicitly promoted. The default database is `models/registry/generated/registry.sqlite3`. Set `SCOPEATLAS_MODEL_REGISTRY` or pass `registry --path PATH` before the operation to use another database. Artifact paths must remain accessible at their registered locations.

## Compare and promote

```sh
uv run scopeatlas registry compare LEFT_ID RIGHT_ID
uv run scopeatlas registry promote MODEL_ID --actor reviewer --reason "Held-out results reviewed"
uv run scopeatlas registry active
uv run scopeatlas registry history
```

Comparison reports configurations and metric differences. Differences are omitted when dataset version, split manifest, taxonomy version or metric support differs. Matching metadata alone does not prove experimental comparability.

Promotion requires a city-held-out split manifest and at least one city-held-out evaluation with a municipality and positive support. Random-split accuracy alone cannot authorize promotion. Review the underlying evaluation evidence and leakage checks before promotion because the registry validates the supplied metadata, not the research procedure. The artifact checksum is verified again on promotion and active selection.

## Roll back

```sh
uv run scopeatlas registry rollback PREVIOUS_MODEL_ID --actor reviewer --reason "Regression found"
```

Rollback requires a previously active model with an intact artifact. The current model is marked rolled back and the selected model becomes active. Promotion retires the previous active model. Both operations record the actor, reason, previous model and timestamp in the event history.

Keep the registry and artifacts backed up together. Actor names are caller-supplied and the local database is not an authenticated or tamper-proof audit system. Only load trusted artifacts.
