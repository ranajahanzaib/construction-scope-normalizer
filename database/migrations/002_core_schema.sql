-- Extends 001_init.sql with the remaining normalized ScopeAtlas tables.
-- permit_records, predictions, annotations and jobs are defined in 001_init.sql.
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS vector;

-- ---------------------------------------------------------------- sources
CREATE TABLE IF NOT EXISTS municipalities (
  municipality_id text PRIMARY KEY,
  name text NOT NULL,
  state_code text,
  country_code text NOT NULL DEFAULT 'US',
  latitude double precision CHECK (latitude BETWEEN -90 AND 90),
  longitude double precision CHECK (longitude BETWEEN -180 AND 180),
  known_limitations text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS data_sources (
  source_id text PRIMARY KEY,
  municipality_id text NOT NULL REFERENCES municipalities(municipality_id),
  portal_url text NOT NULL,
  dataset_id text NOT NULL,
  dataset_url text NOT NULL,
  adapter_type text NOT NULL DEFAULT 'socrata'
    CHECK (adapter_type IN ('socrata','arcgis','csv','json','parquet')),
  record_granularity text NOT NULL,
  license_status text NOT NULL DEFAULT '',
  field_mapping jsonb NOT NULL DEFAULT '{}',
  enabled boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (municipality_id, dataset_id)
);

CREATE TABLE IF NOT EXISTS dataset_versions (
  dataset_version text PRIMARY KEY,
  description text NOT NULL DEFAULT '',
  content_fingerprint text NOT NULL,
  record_count bigint NOT NULL DEFAULT 0 CHECK (record_count >= 0),
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ingestion_runs (
  run_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  source_id text NOT NULL REFERENCES data_sources(source_id),
  dataset_version text REFERENCES dataset_versions(dataset_version),
  status text NOT NULL DEFAULT 'running'
    CHECK (status IN ('running','succeeded','failed','cancelled')),
  checkpoint jsonb NOT NULL DEFAULT '{}',
  records_fetched bigint NOT NULL DEFAULT 0,
  records_written bigint NOT NULL DEFAULT 0,
  records_missing_description bigint NOT NULL DEFAULT 0,
  error_message text NOT NULL DEFAULT '',
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);
CREATE INDEX IF NOT EXISTS ingestion_runs_source ON ingestion_runs(source_id, started_at DESC);

CREATE TABLE IF NOT EXISTS project_groups (
  project_group_id text PRIMARY KEY,
  municipality_id text NOT NULL REFERENCES municipalities(municipality_id),
  grouping_rule text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS permit_revisions (
  revision_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  record_id text NOT NULL REFERENCES permit_records(record_id),
  content_hash text NOT NULL,
  original_description text NOT NULL DEFAULT '',
  source_updated_at timestamptz,
  ingestion_run_id uuid REFERENCES ingestion_runs(run_id),
  observed_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (record_id, content_hash)
);

CREATE INDEX IF NOT EXISTS permit_records_description_fts ON permit_records
  USING gin (to_tsvector('english', processed_description));
CREATE INDEX IF NOT EXISTS permit_records_description_trgm ON permit_records
  USING gin (processed_description gin_trgm_ops);
CREATE INDEX IF NOT EXISTS permit_records_project_group ON permit_records(project_group_id)
  WHERE project_group_id IS NOT NULL;

-- --------------------------------------------------------------- taxonomy
CREATE TABLE IF NOT EXISTS taxonomy_versions (
  taxonomy_version text PRIMARY KEY,
  title text NOT NULL,
  notice text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS taxonomy_nodes (
  taxonomy_version text NOT NULL REFERENCES taxonomy_versions(taxonomy_version),
  node_id text NOT NULL,
  dimension text NOT NULL CHECK (dimension IN ('lifecycle','scope','trade','building_use')),
  label text NOT NULL,
  definition text NOT NULL DEFAULT '',
  lifecycle text,
  terms jsonb NOT NULL DEFAULT '[]',
  aliases jsonb NOT NULL DEFAULT '[]',
  inclusion_criteria text NOT NULL DEFAULT '',
  exclusion_criteria text NOT NULL DEFAULT '',
  deprecated boolean NOT NULL DEFAULT false,
  replaced_by text,
  PRIMARY KEY (taxonomy_version, node_id)
);

CREATE TABLE IF NOT EXISTS taxonomy_edges (
  taxonomy_version text NOT NULL,
  parent_id text NOT NULL,
  child_id text NOT NULL,
  PRIMARY KEY (taxonomy_version, parent_id, child_id),
  FOREIGN KEY (taxonomy_version, parent_id) REFERENCES taxonomy_nodes(taxonomy_version, node_id),
  FOREIGN KEY (taxonomy_version, child_id) REFERENCES taxonomy_nodes(taxonomy_version, node_id),
  CHECK (parent_id <> child_id)
);

CREATE TABLE IF NOT EXISTS municipal_mappings (
  mapping_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  municipality_id text NOT NULL REFERENCES municipalities(municipality_id),
  taxonomy_version text NOT NULL,
  source_field text NOT NULL,
  source_value text NOT NULL,
  node_id text NOT NULL,
  mapping_status text NOT NULL DEFAULT 'candidate'
    CHECK (mapping_status IN ('candidate','accepted','rejected')),
  evidence jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (taxonomy_version, node_id) REFERENCES taxonomy_nodes(taxonomy_version, node_id),
  UNIQUE (municipality_id, taxonomy_version, source_field, source_value, node_id)
);

-- ----------------------------------------------------------- label quality
CREATE TABLE IF NOT EXISTS labeling_functions (
  labeling_function_id text PRIMARY KEY,
  description text NOT NULL DEFAULT '',
  municipality_id text REFERENCES municipalities(municipality_id),
  taxonomy_version text NOT NULL REFERENCES taxonomy_versions(taxonomy_version),
  configuration jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS weak_labels (
  weak_label_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  record_id text NOT NULL REFERENCES permit_records(record_id),
  labeling_function_id text NOT NULL REFERENCES labeling_functions(labeling_function_id),
  taxonomy_version text NOT NULL,
  node_id text,
  abstained boolean NOT NULL DEFAULT false,
  provenance jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (abstained OR node_id IS NOT NULL),
  UNIQUE (record_id, labeling_function_id, taxonomy_version)
);
CREATE INDEX IF NOT EXISTS weak_labels_record ON weak_labels(record_id);

CREATE TABLE IF NOT EXISTS users (
  user_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  username text NOT NULL UNIQUE,
  display_name text NOT NULL DEFAULT '',
  role text NOT NULL DEFAULT 'viewer'
    CHECK (role IN ('viewer','reviewer','adjudicator','admin')),
  password_hash text,
  active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS annotation_assignments (
  assignment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  record_id text NOT NULL REFERENCES permit_records(record_id),
  reviewer_id uuid NOT NULL REFERENCES users(user_id),
  blind boolean NOT NULL DEFAULT true,
  double_annotation boolean NOT NULL DEFAULT false,
  status text NOT NULL DEFAULT 'assigned'
    CHECK (status IN ('assigned','claimed','submitted','cancelled')),
  assigned_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (record_id, reviewer_id)
);
CREATE INDEX IF NOT EXISTS annotation_assignments_reviewer ON annotation_assignments(reviewer_id, status);

CREATE TABLE IF NOT EXISTS adjudications (
  adjudication_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  record_id text NOT NULL REFERENCES permit_records(record_id),
  adjudicator_id uuid NOT NULL REFERENCES users(user_id),
  resolved_annotation_id uuid REFERENCES annotations(annotation_id),
  source_annotation_ids uuid[] NOT NULL DEFAULT '{}',
  primary_scope text,
  rationale text NOT NULL DEFAULT '',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS adjudications_record ON adjudications(record_id);

CREATE TABLE IF NOT EXISTS review_tasks (
  task_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  record_id text NOT NULL REFERENCES permit_records(record_id),
  priority real NOT NULL DEFAULT 0,
  reason text NOT NULL DEFAULT '',
  status text NOT NULL DEFAULT 'open'
    CHECK (status IN ('open','claimed','submitted','adjudicated','closed')),
  claimed_by uuid REFERENCES users(user_id),
  claimed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS review_tasks_queue ON review_tasks(status, priority DESC, created_at);

-- ------------------------------------------------------------ models
CREATE TABLE IF NOT EXISTS model_versions (
  model_id text PRIMARY KEY,
  model_family text NOT NULL,
  model_version text NOT NULL,
  artifact_checksum text NOT NULL,
  training_dataset_version text REFERENCES dataset_versions(dataset_version),
  split_manifest jsonb NOT NULL DEFAULT '{}',
  taxonomy_version text NOT NULL REFERENCES taxonomy_versions(taxonomy_version),
  training_configuration jsonb NOT NULL DEFAULT '{}',
  hyperparameters jsonb NOT NULL DEFAULT '{}',
  evaluation_results jsonb NOT NULL DEFAULT '{}',
  calibration_configuration jsonb NOT NULL DEFAULT '{}',
  inference_format text NOT NULL DEFAULT 'sklearn',
  promotion_status text NOT NULL DEFAULT 'candidate'
    CHECK (promotion_status IN ('candidate','active','retired','rolled_back')),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (model_family, model_version)
);
-- Only one active model at a time.
CREATE UNIQUE INDEX IF NOT EXISTS model_versions_single_active
  ON model_versions ((true)) WHERE promotion_status = 'active';

CREATE TABLE IF NOT EXISTS training_runs (
  training_run_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  model_id text REFERENCES model_versions(model_id),
  status text NOT NULL DEFAULT 'running'
    CHECK (status IN ('running','succeeded','failed','cancelled')),
  random_seed integer,
  git_commit text,
  hardware jsonb NOT NULL DEFAULT '{}',
  dependency_versions jsonb NOT NULL DEFAULT '{}',
  started_at timestamptz NOT NULL DEFAULT now(),
  finished_at timestamptz
);

CREATE TABLE IF NOT EXISTS experiments (
  experiment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name text NOT NULL,
  protocol text NOT NULL
    CHECK (protocol IN ('random','grouped_random','city_held_out','temporal','domain_adaptation','ablation')),
  dataset_version text REFERENCES dataset_versions(dataset_version),
  taxonomy_version text REFERENCES taxonomy_versions(taxonomy_version),
  configuration jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS experiment_folds (
  fold_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  experiment_id uuid NOT NULL REFERENCES experiments(experiment_id) ON DELETE CASCADE,
  held_out_municipality_id text REFERENCES municipalities(municipality_id),
  fold_label text NOT NULL,
  train_count bigint NOT NULL DEFAULT 0,
  test_count bigint NOT NULL DEFAULT 0,
  excluded_overlap_count bigint NOT NULL DEFAULT 0,
  split_manifest_hash text NOT NULL,
  UNIQUE (experiment_id, fold_label)
);

CREATE TABLE IF NOT EXISTS evaluation_metrics (
  metric_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  experiment_id uuid NOT NULL REFERENCES experiments(experiment_id) ON DELETE CASCADE,
  fold_id uuid REFERENCES experiment_folds(fold_id) ON DELETE CASCADE,
  model_id text NOT NULL REFERENCES model_versions(model_id),
  metric_name text NOT NULL,
  -- NULL means unavailable; never store zero as a stand-in.
  metric_value double precision,
  ci_lower double precision,
  ci_upper double precision,
  support bigint,
  details jsonb NOT NULL DEFAULT '{}',
  label_quality text NOT NULL DEFAULT 'weak'
    CHECK (label_quality IN ('weak','human_reviewed','adjudicated_gold')),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS evaluation_metrics_experiment ON evaluation_metrics(experiment_id, metric_name);

-- predictions (001) gain normalized children and an immutability guard
CREATE TABLE IF NOT EXISTS prediction_labels (
  prediction_id uuid NOT NULL REFERENCES predictions(prediction_id),
  dimension text NOT NULL CHECK (dimension IN ('lifecycle','scope','trade','building_use')),
  node_id text NOT NULL,
  rank integer NOT NULL DEFAULT 0,
  probability real CHECK (probability BETWEEN 0 AND 1),
  PRIMARY KEY (prediction_id, dimension, node_id)
);

CREATE TABLE IF NOT EXISTS extracted_entities (
  entity_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  prediction_id uuid REFERENCES predictions(prediction_id),
  record_id text NOT NULL REFERENCES permit_records(record_id),
  entity_type text NOT NULL,
  span_text text NOT NULL,
  start_char integer NOT NULL CHECK (start_char >= 0),
  end_char integer NOT NULL,
  parsed_value double precision,
  original_unit text,
  normalized_value double precision,
  normalized_unit text,
  extraction_method text NOT NULL,
  confidence real CHECK (confidence BETWEEN 0 AND 1),
  negated boolean NOT NULL DEFAULT false,
  uncertain boolean NOT NULL DEFAULT false,
  condition text NOT NULL DEFAULT 'proposed' CHECK (condition IN ('existing','proposed')),
  CHECK (end_char > start_char)
);
CREATE INDEX IF NOT EXISTS extracted_entities_record ON extracted_entities(record_id);

CREATE TABLE IF NOT EXISTS embeddings (
  record_id text NOT NULL REFERENCES permit_records(record_id),
  model_id text NOT NULL REFERENCES model_versions(model_id),
  embedding vector(384) NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (record_id, model_id)
);
CREATE INDEX IF NOT EXISTS embeddings_cosine ON embeddings
  USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS terminology_clusters (
  cluster_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  model_id text REFERENCES model_versions(model_id),
  label text NOT NULL DEFAULT '',
  terms jsonb NOT NULL DEFAULT '[]',
  municipality_ids jsonb NOT NULL DEFAULT '[]',
  proposed_node_id text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS classification_conflicts (
  conflict_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  record_id text NOT NULL REFERENCES permit_records(record_id),
  other_record_id text REFERENCES permit_records(record_id),
  conflict_type text NOT NULL
    CHECK (conflict_type IN ('similar_text_different_label','source_vs_normalized','model_disagreement','taxonomy_inconsistency','ambiguous_activity','contradictory_evidence')),
  similarity real CHECK (similarity BETWEEN 0 AND 1),
  evidence jsonb NOT NULL DEFAULT '{}',
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','confirmed','rejected','resolved')),
  resolved_by uuid REFERENCES users(user_id),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS classification_conflicts_status ON classification_conflicts(status, created_at DESC);

-- ------------------------------------------------------------ operations
CREATE TABLE IF NOT EXISTS exports (
  export_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  export_type text NOT NULL,
  format text NOT NULL CHECK (format IN ('csv','json','jsonl','parquet','markdown')),
  requested_by uuid REFERENCES users(user_id),
  dataset_version text,
  model_id text,
  taxonomy_version text,
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','running','succeeded','failed')),
  artifact_path text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_events (
  event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor_id uuid REFERENCES users(user_id),
  action text NOT NULL,
  entity_type text NOT NULL,
  entity_id text NOT NULL,
  details jsonb NOT NULL DEFAULT '{}',
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_events_entity ON audit_events(entity_type, entity_id, created_at DESC);

-- Extend the 001 jobs table into a durable queue (retries, cancellation, recovery).
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS attempts integer NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS max_attempts integer NOT NULL DEFAULT 3;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS cancel_requested boolean NOT NULL DEFAULT false;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS locked_by text;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS locked_at timestamptz;
CREATE INDEX IF NOT EXISTS jobs_queue ON jobs(status, created_at);

-- ------------------------------------------------------------ immutability
CREATE OR REPLACE FUNCTION forbid_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% on % is not permitted: history is immutable', TG_OP, TG_TABLE_NAME;
END;
$$;

-- Prediction histories and audit events are append-only; reclassification inserts new rows.
-- review_status on predictions is the one mutable field, so only DELETE and other updates are blocked.
CREATE OR REPLACE FUNCTION predictions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'DELETE on predictions is not permitted: history is immutable';
  END IF;
  IF (to_jsonb(NEW) - 'review_status') IS DISTINCT FROM (to_jsonb(OLD) - 'review_status') THEN
    RAISE EXCEPTION 'predictions are immutable; insert a new prediction instead';
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS predictions_immutable ON predictions;
CREATE TRIGGER predictions_immutable BEFORE UPDATE OR DELETE ON predictions
  FOR EACH ROW EXECUTE FUNCTION predictions_guard();

DROP TRIGGER IF EXISTS audit_events_immutable ON audit_events;
CREATE TRIGGER audit_events_immutable BEFORE UPDATE OR DELETE ON audit_events
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();

DROP TRIGGER IF EXISTS annotations_immutable ON annotations;
CREATE TRIGGER annotations_immutable BEFORE UPDATE OR DELETE ON annotations
  FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
