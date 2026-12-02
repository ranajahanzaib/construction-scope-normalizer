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

Use only an approved human label for supervised training and evaluation. Keep source labels and weak labels in separate fields. The current TF-IDF baseline supports a single primary class; retain secondary scopes in their own field and do not flatten them into single-class gold data. The web review studio supports blind scope/trade annotation and stores append-only history in local SQLite. Reviewer assignments, adjudication, gold-set access control, reviewer agreement measurement, and authentication are not implemented. Do not use the local review API as a multi-user production annotation service.
