# Classifier model card template

## Model details

- Model ID, version, owner and date
- Model family, artifact location and SHA-256 checksum
- Code revision, dependencies and runtime
- Taxonomy version and output fields
- Promotion status and intended users

## Training

- Dataset version and checksum
- Split manifest, grouping rules and seed
- Preprocessing and hyperparameters
- Training environment and resource use
- Selection and calibration procedure

## Evaluation

- Held-out cities and class support
- Per-class and per-city metrics
- Calibration, abstention and uncertainty results where measured
- Baselines and comparison protocol
- Known failure cases and leakage checks

## Deployment and limitations

- Input and output contract
- Supported runtime and fallback behavior
- Privacy and security considerations
- Unsupported uses and monitoring plan
- Approval history and rollback artifact

Mark unmeasured fields as unavailable and link the evidence for each reported result.
