-- name: EnqueueJob :one
INSERT INTO jobs (job_type, status, parameters, progress_total)
VALUES ($1, 'pending', $2, $3)
RETURNING *;

-- name: ClaimNextJob :one
UPDATE jobs
SET status = 'running',
    locked_by = $1,
    locked_at = now(),
    started_at = COALESCE(started_at, now()),
    attempts = attempts + 1
WHERE job_id = (
  SELECT job_id FROM jobs
  WHERE status = 'pending' AND NOT cancel_requested AND attempts < max_attempts
  ORDER BY created_at ASC
  FOR UPDATE SKIP LOCKED
  LIMIT 1
)
RETURNING *;

-- name: CompleteJob :one
UPDATE jobs
SET status = 'succeeded',
    progress_current = COALESCE(progress_total, progress_current),
    finished_at = now(),
    locked_by = NULL,
    locked_at = NULL
WHERE job_id = $1
RETURNING *;

-- name: RequestJobCancel :one
UPDATE jobs
SET cancel_requested = true
WHERE job_id = $1
RETURNING *;

-- name: RegisterModelVersion :one
INSERT INTO model_versions (
  model_id, model_family, model_version, artifact_checksum,
  training_dataset_version, split_manifest, taxonomy_version,
  training_configuration, hyperparameters, evaluation_results,
  calibration_configuration, inference_format, promotion_status
) VALUES (
  $1, $2, $3, $4,
  $5, $6, $7,
  $8, $9, $10,
  $11, $12, $13
)
RETURNING *;

-- name: GetActiveModel :one
SELECT * FROM model_versions
WHERE promotion_status = 'active'
LIMIT 1;

-- name: ListModelVersions :many
SELECT * FROM model_versions
ORDER BY created_at DESC;

-- name: ListExperiments :many
SELECT * FROM experiments
ORDER BY created_at DESC;
