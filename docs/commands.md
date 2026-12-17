# Command reference

Run commands from the repository root unless a directory change is shown. Install `uv`, Node.js, `pnpm`, Go and Rust with Cargo. Docker is needed for the Compose stack.

## Setup and services

```sh
make setup
make api                    # Python API on port 8000
make dev                    # Python API with reload
cd apps/web && pnpm dev     # Web workspace on port 3000
```

Run services in separate terminals. To start the full local stack, copy `.env.example` to `.env`, set a unique `POSTGRES_PASSWORD`, then run `docker compose up --build`. Stop it with `docker compose down`. See [deployment](deployment.md).

For separate gateway and rules processes:

```sh
cd services/inference && cargo run --locked
cd services/api && go run ./cmd/scopeatlas
```

Run these from separate terminals starting at the root. The gateway defaults to `http://localhost:8081` for inference. Override with `INFERENCE_URL`. The rules listener uses `INFERENCE_ADDR`, and the gateway uses `API_ADDR`. Set `TAXONOMY_PATH` if the taxonomy file is elsewhere.

## Data and review

```sh
uv run scopeatlas sources
uv run scopeatlas ingest austin-construction-permits --limit 1000
uv run scopeatlas ingest nyc-dob-now-approved-permits --limit 1000 --rate-limit 0.5
uv run scopeatlas ingest nyc-dob-now-approved-permits --input local-permits.parquet
uv run scopeatlas preprocess datasets/processed/austin-construction-permits.jsonl
uv run scopeatlas weak-label datasets/processed/austin-construction-permits-processed.jsonl
uv run scopeatlas splits datasets/processed/austin-construction-permits.jsonl
uv run scopeatlas export-reviewed
```

Use `--output PATH` to change file destinations. Ingestion accepts JSONL or Parquet output. A network import stores page checkpoints in a SQLite sidecar next to its output; use `--checkpoint PATH` to choose another location. `--page-size` and `--rate-limit` configure paging. `--input PATH` imports a local CSV, JSON, JSONL, or Parquet file using the selected source's field mapping. Weak labeling accepts `--config`, `--gold` and `--report`. Splits accept `--seed` and `--method`. See [split protocols](split-protocols.md) for temporal, adaptation and ablation commands. See [weak supervision](weak-supervision.md) and [human review](human-review.md).

The Make targets below accept paths through variables. Quote paths containing spaces when invoking the CLI directly.

```sh
make ingest
make preprocess INPUT=datasets/processed/austin-construction-permits.jsonl
make profile INPUT=datasets/processed/austin-construction-permits.jsonl
make weak-label INPUT=datasets/processed/austin-construction-permits-processed.jsonl
make splits INPUT=datasets/processed/austin-construction-permits.jsonl
make annotations-export
```

The standalone export filter keeps approved rows from an existing JSONL file without joining permit descriptions.

```sh
uv run python scripts/export_annotations.py INPUT.jsonl OUTPUT.jsonl
```

## Training and checks

```sh
make train-baselines ANNOTATIONS=datasets/annotations/approved.jsonl
make evaluate ANNOTATIONS=datasets/annotations/approved.jsonl
make evaluate-cross-city ANNOTATIONS=datasets/annotations/approved.jsonl
make benchmark-inference
make test
make lint
make build
```

Training requires approved examples with at least two classes. Evaluation requires sufficient city and class support. The direct commands are `uv run scopeatlas train ANNOTATIONS` and `uv run scopeatlas evaluate ANNOTATIONS --group municipality_id`. Training accepts `--output`. Use `uv run scopeatlas --help` or `uv run scopeatlas COMMAND --help` for argument details.

The benchmark measures synthetic in-process Python rule timing. Tests cover Python, Go and Rust. Lint includes Python and web checks. Builds compile web, Go and Rust components. Web development also supports `pnpm lint`, `pnpm exec tsc --noEmit`, `pnpm build` and `pnpm start` from `apps/web`.

## Taxonomy versions

Use `uv run scopeatlas taxonomy validate` to validate the current release. The [taxonomy guide](taxonomy.md) covers schemas, deprecations and annotation migrations.

## Terminology analysis

Run `uv run scopeatlas terminology INPUT --output REPORT.json` on records from multiple cities. See [terminology analysis](terminology.md) for configuration and report fields.

## Model registry

Use `uv run scopeatlas registry --help` for registration, comparison, promotion, rollback and verification commands. See the [model registry guide](model-registry.md).

## Database query generation

The repository includes PostgreSQL migrations and a sqlc configuration. With sqlc installed, generate Go query bindings using the command below. The generated bindings are intended for integration work and are not used by the current API.

```sh
sqlc generate -f database/sqlc.yaml
```

For calibration, novelty detection, abstention and evaluation of fixed predictions, see [evaluation](evaluation.md).

## Web workspace

Start the API with `make api` and the web application with `pnpm dev` from `apps/web`. The workspace reads local permit data through the API. The Overview summarizes up to 5,000 records per selection, ordered by record ID. Its scope and confidence charts use the rule baseline, and its map shows mean permit coordinates for each municipality with coordinates available. Review activity comes from approved local studio entries. Held-out metrics appear when recorded in the active model registry.

Use the navigation toggle to collapse the sidebar, or open the command palette with Control or Command and K. Search covers workspace sections, configured datasets, available models, taxonomy scopes and locally ingested permit descriptions. The dataset selector filters the dashboard and permit explorer. The model selector controls Classification lab predictions. Registered models are available when the active registry artifact is a supported scope training bundle. Keep its encoder and dependencies available to the API process.

The map uses local Natural Earth geometry and serves its worker from the web application. It does not require a remote tile service. The source map requires browser WebGL support. Permit lists and chart data remain accessible when the map cannot render.
