# Rules engine card template

## Identity

- Engine name, version and code revision
- Taxonomy version and rule configuration checksum
- Runtime and endpoint
- Maintainer and release date

## Behavior

- Matching and normalization rules
- Evidence and abstention semantics
- Known ambiguities and unsupported inputs
- Score interpretation

## Validation

- Reviewed evaluation set and version
- Coverage, conflicts and agreement measurements
- Regression and parity tests
- Known failure cases and city-specific differences

## Operations

- Input size and latency limits
- Rollback procedure
- Review schedule and change history

Record scores as heuristic unless calibration has been measured on separate reviewed data.
