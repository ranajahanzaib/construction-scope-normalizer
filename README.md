# ScopeAtlas

**Different cities. Different terminology. One construction language.**

ScopeAtlas is an applied research workspace for normalizing municipal construction permit descriptions and testing whether models generalize to cities absent from training. It preserves the original permit description and source metadata, keeps municipal classifications separate from model output, and marks heuristic outputs as unreviewed weak labels.

> **Research status:** The repository currently configures eight official municipal sources across eight cities and supports Socrata, ArcGIS REST, CSV/JSON downloads, and local CSV/JSON/JSONL/Parquet imports. It also provides a working preprocessing core, transparent rule baseline, annotation-gated TF-IDF classifier, city-held-out split utility, Python API, Rust rules service, Go gateway, PostgreSQL schema, and responsive web workspace. No permit corpus, approved human annotations, trained/registered model, benchmark results, or scientific findings are included. Raw sources must be ingested locally and source-specific redistribution terms must be reviewed before sharing any data.

![ScopeAtlas overview and Classification Lab](docs/screenshots/overview.png)
*Local ScopeAtlas workspace populated with 150 ingested permits across three municipalities (Austin, Chicago, Seattle) and live rule-baseline normalization in the Classification Lab.*

## Start locally

Prerequisites: Python and `uv`, Node.js and `pnpm`, Go, Rust/Cargo. Use the package managers to resolve current dependency versions.

```bash
make setup
make api                 # FastAPI on localhost:8000
# in another terminal:
cd apps/web && pnpm dev  # Next.js on localhost:3000
```

For the container stack, copy `.env.example` to `.env`, set a unique local `POSTGRES_PASSWORD`, then run `docker compose up --build`:

```bash
cp .env.example .env
# Set POSTGRES_PASSWORD in .env before starting Compose.
docker compose up --build
```

The dashboard is at `http://localhost:3000`; exposed service ports bind to localhost. PostgreSQL initializes the schema on first startup. The dashboard reads the processed JSONL corpus, and its classification lab calls the Python rule baseline through a same-origin Next.js proxy.

## Data and reproducible workflows

```bash
uv run scopeatlas sources
uv run scopeatlas ingest austin-construction-permits --limit 1000
uv run scopeatlas preprocess datasets/processed/austin-construction-permits.jsonl
uv run scopeatlas weak-label datasets/processed/austin-construction-permits-processed.jsonl
uv run scopeatlas splits datasets/processed/austin-construction-permits.jsonl
```

The source adapter handles Socrata pagination, bounded retries, deterministic ID ordering and selected-field requests. Configure extra sources by extending `datasets/manifests/sources.json` with actual portal field names. Use bounded `--limit` for exploratory ingestion. Full offset pagination over a changing public dataset is not a transactionally consistent snapshot; retain the manifest, ingestion timestamp and content hashes when constructing a research snapshot.

The current manifest includes Chicago (`ydr8-5enu`), Seattle (`76t5-zqzr`), Austin (`3syk-w9eu`), Los Angeles (`gwh9-jnip`), San Francisco (`i98e-djp9`) and New Orleans (`rcm3-fn58`). Their official portals expose work descriptions. In particular, Austin describes building, electrical, mechanical, plumbing and driveway/sidewalk permits; Chicago has work descriptions and work types; Seattle provides a description plus mapped permit classes. These represent different kinds of permits and should not be treated as equivalent project-level observations. See [source notes](docs/data-sources.md).

## Human labels, training and evaluation

Weak supervision supports configurable municipal crosswalks, keyword rules, conflict detection and coverage reports. See [Weak supervision](docs/weak-supervision.md).

Training accepts **approved human annotations only**. The export command joins annotations with processed descriptions and municipality IDs. Weak labels and municipal permit types are not accepted as ground truth.

```bash
make annotations-export
make train-baselines ANNOTATIONS=datasets/annotations/approved.jsonl
make evaluate-cross-city ANNOTATIONS=datasets/annotations/approved.jsonl
```

The baseline is a CPU-capable scikit-learn TF-IDF/logistic regression pipeline. Evaluation fits separately for each held-out municipality, and the split manifest records exact and near matches, numeric templates and known project links excluded from each training fold. These heuristics still need source-aware review; no test city should influence feature design, calibration or model selection.

## Workspace tour

| Source inventory & taxonomy | Blind review studio |
| --- | --- |
| ![Source inventory and taxonomy](docs/screenshots/sources-taxonomy.png) | ![Review studio](docs/screenshots/review-studio.png) |
| Configured Socrata adapters and versioned analytical taxonomy (`v1.1.0`). | Blind human annotation queue with immutable approval history. |

## Architecture

```mermaid
flowchart TD
  P[Municipal portals] --> I[Socrata ingestion]
  I --> C[Canonical JSONL or Parquet]
  C --> N[Preprocessing]
  N --> W[Weak labels]
  C --> A[Human review]
  A --> E[Approved annotation export]
  E --> T[Training and held-city evaluation]
  U[Next.js workspace] --> API[Python research API]
  API --> C
  API --> S[Local SQLite review history]
  G[Go gateway] --> R[Rust rules API]
  DB[(PostgreSQL schema)]
```

The Rust endpoint currently implements an independent deterministic rules service, not ONNX inference. The Go process is a minimal HTTP gateway. PostgreSQL migrations define immutable prediction history, annotations, jobs and pgvector enablement; the initial user-facing API currently uses local JSONL and does not yet connect to PostgreSQL. These boundaries are documented so no live integration is implied.

## Commands

See the [command reference](docs/commands.md) for setup, ingestion, review, training, evaluation, service commands and checks. The [API reference](docs/api.md) lists routes and request examples.

## Documentation

- [Research readiness](docs/research-readiness.md)
- [Architecture](docs/architecture.md)
- [Data sources and limitations](docs/data-sources.md)
- [Taxonomy](docs/taxonomy.md)
- [Preprocessing and entity candidates](docs/preprocessing.md)
- [Entity extraction](docs/entity-extraction.md)
- [Weak supervision](docs/weak-supervision.md)
- [Cross-municipality terminology](docs/terminology.md)
- [Model training](docs/model-training.md)
- [Confidence calibration](docs/confidence-calibration.md)
- [Evaluation and abstention](docs/evaluation.md)
- [Inference optimization](docs/inference-optimization.md)
- [Human review](docs/human-review.md)
- [Dataset cards](docs/dataset-cards/README.md)
- [Model card templates](docs/model-cards/README.md)
- [Model registry](docs/model-registry.md)
- [Training and evaluation protocol](docs/cross-city-evaluation.md)
- [Annotation format](docs/annotation-guidelines.md)
- [Deployment](docs/deployment.md)
- [Known limitations](docs/limitations.md)

## Attribution & Data Source Licenses

Municipal source data remain subject to each source portal’s terms and applicable law; the project license does not grant rights over source data.

## Citation

Citation metadata is available in [CITATION.cff](CITATION.cff).

## License & Custom Work

[![Hire me](https://img.shields.io/badge/Open%20to%20work-work%40withrana.com-brightgreen)](mailto:work@withrana.com) [![LinkedIn](https://img.shields.io/badge/LinkedIn-workwithrana-0A66C2?style=flat&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/workwithrana)
[![Upwork](https://img.shields.io/badge/Upwork-Hire%20Me-14A800?style=flat&logo=upwork&logoColor=white)](https://www.upwork.com/freelancers/~01bbcf6edb91a8df5f)
[![Contra](https://img.shields.io/badge/Contra-Hire%20Me-000000?style=flat)](https://contra.com/ranajahanzaib/)

**License:** MIT, see [LICENSE](LICENSE). Free for personal, academic, and commercial use.

**Author:** Rana Jahanzaib

**Need this built for your stack?** Email me what you're working on: work@withrana.com
