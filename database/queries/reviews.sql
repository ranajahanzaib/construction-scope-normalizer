-- name: InsertPrediction :one
INSERT INTO predictions (
  record_id, model_version, taxonomy_version, primary_scope,
  secondary_scopes, construction_lifecycle, building_use, trades,
  extracted_entities, calibrated_probabilities, confidence_score,
  novelty_score, review_status
) VALUES (
  $1, $2, $3, $4,
  $5, $6, $7, $8,
  $9, $10, $11,
  $12, $13
)
RETURNING *;

-- name: ListPredictionsByRecord :many
SELECT * FROM predictions
WHERE record_id = $1
ORDER BY created_at DESC;

-- name: InsertAnnotation :one
INSERT INTO annotations (
  record_id, reviewer_id, taxonomy_version, primary_scope,
  secondary_scopes, trades, entities, evidence_spans,
  reviewer_notes, insufficient_information, annotation_status, is_gold
) VALUES (
  $1, $2, $3, $4,
  $5, $6, $7, $8,
  $9, $10, $11, $12
)
RETURNING *;

-- name: ListAnnotationsByRecord :many
SELECT * FROM annotations
WHERE record_id = $1
ORDER BY created_at DESC;

-- name: ExportApprovedAnnotations :many
SELECT a.*, p.processed_description, p.municipality_id
FROM annotations a
JOIN permit_records p ON p.record_id = a.record_id
WHERE a.annotation_status = 'approved'
ORDER BY a.created_at ASC;

-- name: ClaimNextReviewTask :one
UPDATE review_tasks
SET status = 'claimed',
    claimed_by = $1,
    claimed_at = now()
WHERE task_id = (
  SELECT task_id FROM review_tasks
  WHERE status = 'open'
  ORDER BY priority DESC, created_at ASC
  FOR UPDATE SKIP LOCKED
  LIMIT 1
)
RETURNING *;

-- name: InsertAuditEvent :one
INSERT INTO audit_events (actor_id, action, entity_type, entity_id, details)
VALUES ($1, $2, $3, $4, $5)
RETURNING *;
