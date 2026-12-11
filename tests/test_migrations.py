from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = ROOT / "database" / "migrations"
QUERIES_DIR = ROOT / "database" / "queries"


def test_core_tables_defined_across_migrations():
    sql = "\n".join(p.read_text() for p in sorted(MIGRATIONS_DIR.glob("*.sql")))
    expected_tables = [
        "municipalities",
        "data_sources",
        "ingestion_runs",
        "dataset_versions",
        "permit_records",
        "permit_revisions",
        "project_groups",
        "taxonomy_versions",
        "taxonomy_nodes",
        "taxonomy_edges",
        "municipal_mappings",
        "labeling_functions",
        "weak_labels",
        "annotations",
        "annotation_assignments",
        "adjudications",
        "model_versions",
        "training_runs",
        "experiments",
        "experiment_folds",
        "evaluation_metrics",
        "predictions",
        "prediction_labels",
        "extracted_entities",
        "embeddings",
        "terminology_clusters",
        "classification_conflicts",
        "review_tasks",
        "jobs",
        "exports",
        "users",
        "audit_events",
    ]
    for table in expected_tables:
        assert f"CREATE TABLE IF NOT EXISTS {table}" in sql, f"Missing table: {table}"


def test_immutability_triggers_present():
    sql = (MIGRATIONS_DIR / "002_core_schema.sql").read_text()
    for trigger in ("predictions_immutable", "audit_events_immutable", "annotations_immutable"):
        assert f"CREATE TRIGGER {trigger}" in sql


def test_sqlc_config_and_queries_present():
    assert (ROOT / "database" / "sqlc.yaml").is_file()
    query_files = list(QUERIES_DIR.glob("*.sql"))
    assert len(query_files) >= 3
    for qf in query_files:
        assert "-- name:" in qf.read_text()
