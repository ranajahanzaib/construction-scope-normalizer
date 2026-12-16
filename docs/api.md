# API reference

The local Python research API runs on port 8000 with `make api`. Interactive request schemas are available at `/docs` and the OpenAPI document at `/openapi.json`. The web workspace proxies requests to this service. See [local deployment](deployment.md) for service boundaries.

## Python routes

| Method and path | Behavior |
| --- | --- |
| `GET /health` | Service health and name. |
| `GET /api/v1/taxonomy` | Versioned scope, trade and building-use taxonomy. |
| `POST /api/v1/classify` | Classify a description using deterministic rules. Returns scope candidates, evidence, heuristic scores and entity candidates. |
| `GET /api/v1/overview` | Counts and description coverage for the configured local data. |
| `GET /api/v1/permits` | Paginated local permits. Accepts `offset` (default 0), `limit` (1–100), `municipality_id` and `query`. |
| `GET /api/v1/reviews` | Recent annotation history. Accepts `limit` (1–100). |
| `GET /api/v1/permits/{record_id}/reviews` | History for a permit. |
| `POST /api/v1/reviews` | Append a draft or approved annotation for an existing permit. |
| `POST /api/v1/review-tasks` | Admin: create an assigned review task. |
| `GET /api/v1/review-tasks?reviewer_id=...` | Reviewer: prioritized blind assignments. |
| `GET /api/v1/review-tasks/{record_id}` | Reviewer: frozen blind description. |
| `POST /api/v1/review-tasks/{record_id}/submissions` | Reviewer: submit an independent annotation. |
| `POST /api/v1/review-tasks/{record_id}/reassign` | Admin: replace an unsubmitted assignment. |
| `GET, POST /api/v1/review-tasks/{record_id}/adjudication` | Assigned adjudicator: inspect or resolve submissions. |
| `POST /api/v1/review-tasks/{record_id}/lock-gold` | Assigned adjudicator: lock a resolved record. |
| `GET /api/v1/review-queue; GET /api/v1/review-agreement` | Admin: priority factors and agreement. |
| `POST /api/v1/review-exports` | Admin: create or retrieve a versioned snapshot. |
| `GET /api/v1/reviews/export` | Return approved legacy annotations. Managed review exports use the versioned endpoint. |
| `GET /api/v1/reviews/export.csv` | Download approved legacy annotations as spreadsheet-safe CSV. |

```sh
curl -s http://localhost:8000/health
curl -s 'http://localhost:8000/api/v1/permits?limit=10&municipality_id=austin-tx'
curl -s http://localhost:8000/api/v1/classify \
  -H 'Content-Type: application/json' \
  -d '{"description":"Replace existing roof"}'
```

Classification requires a description of 1–12,000 characters. Scores are heuristic and results are unreviewed. Invalid request fields return HTTP 422.

A review request takes `record_id`, `reviewer_id`, `primary_scope`, optional `secondary_scopes`, `trades`, `evidence_spans`, `reviewer_notes`, `insufficient_information` and `annotation_status` (`draft` or `approved`). Supply an existing record ID and valid taxonomy IDs. A primary scope is required unless information is marked insufficient. The API assigns the annotation ID, timestamp and taxonomy version. Unknown records return HTTP 404 and invalid taxonomy values return HTTP 422.

```sh
curl -s http://localhost:8000/api/v1/reviews \
  -H 'Content-Type: application/json' \
  -d '{"record_id":"REPLACE_WITH_RECORD_ID","reviewer_id":"local-reviewer","primary_scope":"envelope.roofing","annotation_status":"draft"}'
```

Legacy routes are intended for trusted local use and accept caller-supplied reviewer IDs. The managed review routes require bearer credentials. See [human review](human-review.md) for credential setup and the assignment, adjudication, gold-lock and versioned export endpoints.

## Gateway and rules service

The Go gateway on port 8080 provides `GET /health`, `GET /api/v1/taxonomy` and `POST /api/v1/classify`. It forwards classification to the Rust service on port 8081, which also provides those three routes. Both limit classification request bodies to 16 KiB. Rust validates description length in bytes and uses its own matching implementation. Its outputs can differ from Python results.

```sh
curl -s http://localhost:8080/api/v1/classify \
  -H 'Content-Type: application/json' \
  -d '{"description":"Replace existing roof"}'
```
