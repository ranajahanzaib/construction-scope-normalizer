# Human review

The local review service supports independent assignments, blind review,
adjudication and locked gold datasets. Ingest permits first or point
`SCOPEATLAS_DATA` to canonical JSONL or Parquet. Set
`SCOPEATLAS_REVIEWS_DB` to choose the SQLite database. Keep a backup of the
database, which contains assignments, submissions and immutable exports.

## Configure access

Set `SCOPEATLAS_REVIEW_ADMIN_TOKEN` to a random secret of at least 32
characters in the API environment. Keep it separate from reviewer credentials.
Without it, administration endpoints are disabled. Generate a secret with
`python -c 'import secrets; print(secrets.token_urlsafe(32))'` and store it
securely.

Issue a separate credential to each reviewer and adjudicator on the trusted
host. The command prints the token once. Deliver it securely to its owner.
Issuing again rotates the token. Revoke access when needed.

```sh
uv run scopeatlas review-identity issue reviewer-a
uv run scopeatlas review-identity issue reviewer-b
uv run scopeatlas review-identity issue adjudicator
uv run scopeatlas review-identity revoke reviewer-a
```

Requests use `Authorization: Bearer TOKEN`. Reviewer credentials are bound to
one identity. Administrators manage assignments and exports. Use TLS and
network access controls for any remote access. The legacy API and studio
remain intended for trusted local use.

## Assign and review

Create a task with the administration token. Supply two distinct registered
reviewers and a separate adjudicator. Optional signals range from zero to one.
Category is a taxonomy scope ID. The task captures the processed description
and municipality at assignment time.

```sh
curl -s http://localhost:8000/api/v1/review-tasks \
  -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' \
  -d '{"record_id":"permit-123","reviewers":["reviewer-a","reviewer-b"],"adjudicator":"adjudicator","confidence":0.3,"novelty":0.8,"disagreement":0.6,"conflict":true,"category":"envelope.roofing"}'
```

The administration queue at `GET /api/v1/review-queue` ranks tasks using
available low confidence, novelty, disagreement and conflict signals, plus
inverse category and municipality frequencies among tasks. Missing signals
are omitted. Reviewers receive a prioritized list without the scores,
municipal labels, predictions or other submissions.

An administrator can replace an unsubmitted assignment with
`POST /api/v1/review-tasks/{record_id}/reassign`. Supply
`previous_reviewer`, `new_reviewer` and a reason. The replacement must have
an active credential. Submitted reviews and adjudicated or gold-locked tasks
cannot be reassigned.

```sh
curl -s 'http://localhost:8000/api/v1/review-tasks?reviewer_id=reviewer-a' \
  -H "Authorization: Bearer $REVIEWER_A_TOKEN"
curl -s 'http://localhost:8000/api/v1/review-tasks/permit-123?reviewer_id=reviewer-a' \
  -H "Authorization: Bearer $REVIEWER_A_TOKEN"
curl -s http://localhost:8000/api/v1/review-tasks/permit-123/submissions \
  -H "Authorization: Bearer $REVIEWER_A_TOKEN" -H 'Content-Type: application/json' \
  -d '{"record_id":"permit-123","reviewer_id":"reviewer-a","primary_scope":"envelope.roofing","annotation_status":"approved"}'
```

Each reviewer submits independently once. Optional fields include
`secondary_scopes`, `trades`, `evidence_spans`, `reviewer_notes` and
`insufficient_information`. Mark insufficient information when no scope can
be selected. The text itself may contain place names, so review source text
for identifying clues when strict blinding is required.

## Agreement and adjudication

Matching primary scope, secondary scopes, trades and insufficient-information
flags resolve automatically. Disagreement requires the assigned adjudicator.
The adjudicator can view both submissions only after both are complete.

```sh
curl -s 'http://localhost:8000/api/v1/review-tasks/permit-123/adjudication?reviewer_id=adjudicator' \
  -H "Authorization: Bearer $ADJUDICATOR_TOKEN"
curl -s http://localhost:8000/api/v1/review-tasks/permit-123/adjudication \
  -H "Authorization: Bearer $ADJUDICATOR_TOKEN" -H 'Content-Type: application/json' \
  -d '{"record_id":"permit-123","reviewer_id":"adjudicator","primary_scope":"envelope.roofing","reason":"Reviewed source evidence"}'
```

Adjudications are immutable and require a reason. The administration endpoint
`GET /api/v1/review-agreement` reports primary agreement, Cohen's kappa,
secondary and trade Jaccard agreement, and insufficient-information agreement.
Kappa is unavailable when expected agreement is one. Reports include pooled
and reviewer-pair results.

## Gold protection and exports

The assigned adjudicator can lock a resolved record as gold using
`POST /api/v1/review-tasks/permit-123/lock-gold` with
`{"reviewer_id":"adjudicator"}`. Locked records cannot be changed and are
excluded from training exports. Records already released for training cannot
be locked as gold. Historical exports made before this protection was
installed must be checked separately.

Create immutable snapshots with the administration endpoint
`POST /api/v1/review-exports` and a body such as
`{"version":"2026-12-15","gold":true}`. Training is the default kind.
The same version and kind always return the original snapshot. The manifest
contains the SHA-256 of the canonical UTF-8 JSONL bytes and the record count.

```sh
uv run scopeatlas export-reviewed --version 2026-12-15 --output training.jsonl
uv run scopeatlas export-reviewed --version 2026-12-15 --gold --output gold.jsonl
```

The CLI writes the JSONL and a matching `.manifest.json` file. Managed records
are excluded from the legacy permit and review routes. The unversioned
`export-reviewed` command and `GET /api/v1/reviews/export` retain the legacy
workflow only. Assign a record before independent review and use versioned
exports for managed records. Keep gold exports separate from training data.

See [annotation guidelines](annotation-guidelines.md) and
[the taxonomy](taxonomy.md) for label definitions.
