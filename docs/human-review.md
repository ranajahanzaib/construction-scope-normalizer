# Human review

Start the local Python API and web workspace as described in the [README](../README.md). Ingest permits first or point `SCOPEATLAS_DATA` to a canonical JSONL or Parquet file. Review records must exist in the configured dataset.

## Annotate

Use the review studio to inspect a description, choose a primary scope and optional secondary scopes and trades, or mark the information insufficient. Record supporting evidence and notes where available. The studio offers a blind view for annotation. Follow the [annotation guidelines](annotation-guidelines.md) and [taxonomy](taxonomy.md) when selecting labels.

The API accepts draft or approved submissions and appends each submission to local SQLite history. A later submission does not erase an earlier one. Set `SCOPEATLAS_REVIEWS_DB` to choose a different database path. Reviewer IDs are supplied by the caller and are not authenticated.

## Export and audit

```sh
make annotations-export
# Or choose an output path
make annotations-export OUTPUT=/tmp/approved-reviews.jsonl
```

The export joins approved history entries to descriptions and municipality IDs from the configured dataset. Entries without a matching permit are skipped. Inspect repeated record IDs and resolve disagreements before training. The export can include insufficient-information records without a scope; the trainer filters out records without a scope ID.

The API also exposes review history and approved exports. See [API reference](api.md) for routes and request fields. The local studio has no authenticated reviewer assignment, independent double annotation, adjudication or enforced gold-set protection. Do not use it as a multi-user production annotation service. Keep reviewed exports separate from [weak labels](weak-supervision.md).
