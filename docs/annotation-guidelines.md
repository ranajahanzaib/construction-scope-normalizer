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

Use only approved human labels for supervised training and evaluation. Keep source labels and weak labels in separate fields. The legacy TF-IDF baseline supports a single primary class. The family trainer retains primary and secondary scopes as multi-label targets and accepts explicit lifecycle, trade and building use annotations. Leave dimensions unannotated when evidence is insufficient; do not infer labels from municipal categories. The [managed review workflow](human-review.md) supports independent assignments, adjudication, agreement reporting and locked gold exports. The legacy web studio stores append-only history locally and is intended for trusted local use.
