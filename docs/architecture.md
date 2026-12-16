# Architecture

The repository is a polyglot research monorepo. Python provides source adapters, canonical record processing, weak-label rules, approved-annotation scikit-learn workflows, and the research API. Rust provides a deterministic inference service; Go provides a gateway with request-size limits and security headers. Next.js provides the research dashboard and review studio. The review API stores annotations in local SQLite. PostgreSQL migrations define permit, prediction, annotation, and job tables, but application persistence does not currently use PostgreSQL.

## Data flow

`datasets/manifests/sources.json` maps official municipal fields into canonical records. The ingestion adapters support Socrata APIs, ArcGIS REST feature queries, CSV and JSON downloads, and local CSV, JSON, JSONL, and Parquet imports. Source classification stays in `source_classifications`; prediction records use separate API/database contracts. Original text is preserved, a processed copy gets conservative email/phone redaction, and text features are derived at runtime. Hashes support duplicate checks and reproducibility.

```mermaid
flowchart LR
  P[Municipal open data portals] --> I[Configured Python source adapters]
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

Ingestion retries transient HTTP responses, applies a configurable delay between pages, validates mapped fields, and writes each committed page to a per-output SQLite checkpoint before materializing JSONL or Parquet. Interrupted paged imports resume from the committed offset. Sources with an update timestamp use an inclusive timestamp cursor and upsert by record ID; offset-only sources are re-read on a later run. Mutable sources can still shift under offset pagination, so snapshot consistency must be established before benchmark use. Network requests use configured HTTPS portals, do not follow redirects, and select only mapped fields. The original description may contain incidental personal information; only conservative email/phone redaction is applied, so inspect data carefully before redistribution.
