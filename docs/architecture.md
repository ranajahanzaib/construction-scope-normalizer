# Architecture

The repository is a polyglot research monorepo. Python provides source adapters, canonical record processing, weak-label rules, approved-annotation scikit-learn workflows, and the research API. Rust provides a deterministic inference service; Go provides a gateway with request-size limits and security headers. Next.js provides the research dashboard and review studio. The review API stores annotations in local SQLite. PostgreSQL migrations define permit, prediction, annotation, and job tables, but application persistence does not currently use PostgreSQL.

## Data flow

`datasets/manifests/sources.json` maps official Socrata fields into canonical records. The source classification stays in `source_classifications`; prediction records use separate API/database contracts. Original text is preserved, a processed copy gets conservative email/phone redaction, and text features are derived at runtime. Hashes support duplicate checks and reproducibility.

```mermaid
flowchart LR
  P[Municipal open data portals] --> I[Python Socrata adapter]
  I --> J[Canonical JSONL]
  J --> X[Preprocessing and candidate entities]
  X --> A[Reviewed annotation export]
  A --> M[TF-IDF classifier]
  M --> E[City-held-out evaluation]
  W[Next.js workspace] --> API[Python API]
  G[Go gateway] --> R[Rust rules endpoint]
  DB[(PostgreSQL schema)] -. not connected to application persistence .-> API
```

## Reliability boundaries

Ingestion retries common transient HTTP responses and orders pages by source key, but a mutable source can still shift under offset pagination. Snapshot consistency must be established before benchmark use. Local ingestion stores only selected fields and excludes contact columns. The original description may contain incidental PII; only a simple email/phone redactor is applied, so inspect data carefully before redistribution.
