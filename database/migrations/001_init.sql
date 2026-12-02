CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS permit_records (
 record_id text PRIMARY KEY, source_id text NOT NULL, source_record_id text NOT NULL,
 municipality_id text NOT NULL, source_url text NOT NULL, record_granularity text NOT NULL,
 source_permit_type text NOT NULL DEFAULT '', source_work_type text NOT NULL DEFAULT '',
 original_description text NOT NULL DEFAULT '', processed_description text NOT NULL DEFAULT '',
 issued_date date, project_group_id text, building_use text NOT NULL DEFAULT 'unknown',
 latitude double precision, longitude double precision, source_updated_at timestamptz,
 ingested_at timestamptz NOT NULL DEFAULT now(), content_hash text NOT NULL,
 dataset_version text NOT NULL, UNIQUE(source_id,source_record_id)
);
CREATE INDEX IF NOT EXISTS permit_records_city_date ON permit_records(municipality_id,issued_date);
CREATE INDEX IF NOT EXISTS permit_records_source_hash ON permit_records(source_id,content_hash);
CREATE TABLE IF NOT EXISTS predictions (
 prediction_id uuid PRIMARY KEY DEFAULT gen_random_uuid(), record_id text NOT NULL REFERENCES permit_records(record_id),
 model_version text NOT NULL, taxonomy_version text NOT NULL, primary_scope text NOT NULL,
 secondary_scopes jsonb NOT NULL DEFAULT '[]', construction_lifecycle text NOT NULL DEFAULT 'unknown',
 building_use text NOT NULL DEFAULT 'unknown', trades jsonb NOT NULL DEFAULT '[]',
 extracted_entities jsonb NOT NULL DEFAULT '[]', calibrated_probabilities jsonb NOT NULL DEFAULT '{}',
 confidence_score real NOT NULL CHECK(confidence_score BETWEEN 0 AND 1), novelty_score real NOT NULL CHECK(novelty_score BETWEEN 0 AND 1),
 review_status text NOT NULL DEFAULT 'unreviewed', created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS predictions_record_history ON predictions(record_id,created_at DESC);
CREATE TABLE IF NOT EXISTS annotations (
 annotation_id uuid PRIMARY KEY DEFAULT gen_random_uuid(), record_id text NOT NULL REFERENCES permit_records(record_id),
 reviewer_id text NOT NULL, taxonomy_version text NOT NULL, primary_scope text,
 secondary_scopes jsonb NOT NULL DEFAULT '[]', trades jsonb NOT NULL DEFAULT '[]', entities jsonb NOT NULL DEFAULT '[]',
 evidence_spans jsonb NOT NULL DEFAULT '[]', reviewer_notes text NOT NULL DEFAULT '',
 insufficient_information boolean NOT NULL DEFAULT false, annotation_status text NOT NULL DEFAULT 'draft',
 is_gold boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now(),
 CHECK(NOT is_gold OR annotation_status='approved')
);
CREATE INDEX IF NOT EXISTS annotations_review_queue ON annotations(annotation_status,created_at);
CREATE TABLE IF NOT EXISTS jobs (
 job_id uuid PRIMARY KEY DEFAULT gen_random_uuid(), job_type text NOT NULL, status text NOT NULL,
 parameters jsonb NOT NULL DEFAULT '{}', progress_current bigint NOT NULL DEFAULT 0,
 progress_total bigint, log text NOT NULL DEFAULT '', started_at timestamptz,
 finished_at timestamptz, created_at timestamptz NOT NULL DEFAULT now()
);
