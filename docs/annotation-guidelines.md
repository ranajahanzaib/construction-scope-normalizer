# Annotation data contract

Training input is JSON Lines with one reviewed example per line:

```json
{
  "record_id": "...",
  "municipality_id": "seattle-wa",
  "description": "Replace existing roof covering",
  "scope_id": "envelope.roofing",
  "annotation_status": "approved"
}
```

Use only approved human labels for supervised training and evaluation. Keep source labels and weak labels in separate fields. The current TF-IDF baseline supports a single primary class; retain secondary scopes in their own field and do not flatten them into single-class gold data. The [managed review workflow](human-review.md) supports independent assignments, adjudication, agreement reporting and locked gold exports. The legacy web studio stores append-only history locally and is intended for trusted local use.
