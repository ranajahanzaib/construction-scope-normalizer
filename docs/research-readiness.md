# Research readiness

ScopeAtlas provides tools for exploring municipal permit descriptions and preparing cross-city classification research. Its current capabilities and evidence limits are summarized here so users can distinguish working software from validated research results.

## Available workflows

- Ingest records from eight configured municipal sources into canonical JSONL or Parquet files using resumable checkpoints and source-specific adapters.
- Normalize descriptions, generate transparent weak-label candidates, and inspect rule-based classifications.
- Capture draft and approved human annotations in a local append-only history and export approved labels.
- Train a CPU-compatible TF-IDF/logistic-regression baseline from approved annotations.
- Register model artifacts locally, compare recorded results, and manage explicit promotion and rollback.
- Prepare and run city-held-out evaluation folds with known leakage groups excluded from each training fold.
- Calibrate supplied probabilities and evaluate novelty, abstention and classification metrics using separate partitions.
- Manage independent review assignments, adjudication, gold locking and versioned exports locally.
- Explore the source inventory, taxonomy, classification lab, research protocol, and review studio in the web application.

The Go gateway, Rust rules service, Python API, and PostgreSQL schema are separate components. The web application currently uses the Python API; permit, prediction, annotation, and job persistence is not integrated with PostgreSQL.

## Evidence limits

No permit corpus, human-reviewed annotations, adjudicated gold set, trained model artifact, model card, benchmark result, or research finding is included. The configured sources have different record types and classification conventions. Split checks detect some near-duplicate descriptions, numeric templates and linked projects, but can miss permit revisions and other relationships. Review the [split protocols](split-protocols.md) and their evidence before using a snapshot. Rule scores are heuristic evidence signals, not calibrated probabilities.

Before reporting scientific results, researchers need a reproducible source snapshot, source-specific terms review, comparable units of analysis, representative human annotations across held-out municipalities, and a leakage review. These prerequisites are described in the [data source notes](data-sources.md), [annotation guidelines](annotation-guidelines.md), and [cross-city evaluation protocol](cross-city-evaluation.md).

## Not included in the current release

Semantic model training, production ONNX serving, Python/Rust parity checks, a connected production Go/PostgreSQL API, production authentication, persisted background jobs, geographic or embedding atlases, and the broader experiment and error-analysis workspaces are not implemented.
