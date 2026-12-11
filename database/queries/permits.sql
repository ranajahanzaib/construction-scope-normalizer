-- name: UpsertMunicipality :one
INSERT INTO municipalities (
  municipality_id, name, state_code, country_code, latitude, longitude, known_limitations
) VALUES (
  $1, $2, $3, $4, $5, $6, $7
)
ON CONFLICT (municipality_id) DO UPDATE SET
  name = EXCLUDED.name,
  state_code = EXCLUDED.state_code,
  latitude = EXCLUDED.latitude,
  longitude = EXCLUDED.longitude,
  known_limitations = EXCLUDED.known_limitations
RETURNING *;

-- name: ListMunicipalities :many
SELECT * FROM municipalities
ORDER BY name ASC;

-- name: GetMunicipality :one
SELECT * FROM municipalities
WHERE municipality_id = $1;

-- name: ListDataSources :many
SELECT * FROM data_sources
ORDER BY source_id ASC;

-- name: UpsertPermitRecord :one
INSERT INTO permit_records (
  record_id, source_id, source_record_id, municipality_id, source_url,
  record_granularity, source_permit_type, source_work_type,
  original_description, processed_description, issued_date,
  project_group_id, building_use, latitude, longitude,
  source_updated_at, content_hash, dataset_version
) VALUES (
  $1, $2, $3, $4, $5,
  $6, $7, $8,
  $9, $10, $11,
  $12, $13, $14, $15,
  $16, $17, $18
)
ON CONFLICT (source_id, source_record_id) DO UPDATE SET
  processed_description = EXCLUDED.processed_description,
  content_hash = EXCLUDED.content_hash,
  dataset_version = EXCLUDED.dataset_version,
  source_updated_at = EXCLUDED.source_updated_at
RETURNING *;

-- name: GetPermitRecord :one
SELECT * FROM permit_records
WHERE record_id = $1;

-- name: ListPermitRecords :many
SELECT * FROM permit_records
WHERE ($1::text = '' OR municipality_id = $1)
  AND ($2::text = '' OR to_tsvector('english', processed_description) @@ plainto_tsquery('english', $2))
ORDER BY ingested_at DESC, record_id ASC
LIMIT $3 OFFSET $4;

-- name: CountPermitRecords :one
SELECT count(*) FROM permit_records
WHERE ($1::text = '' OR municipality_id = $1)
  AND ($2::text = '' OR to_tsvector('english', processed_description) @@ plainto_tsquery('english', $2));
