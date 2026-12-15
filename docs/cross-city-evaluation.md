# Cross-city evaluation

The primary benchmark tests description-only generalization to an unseen
municipality. `scopeatlas splits` creates one fold per municipality and removes
training records connected to held-out records by exact text, near text,
numeric templates or project links. The [split protocols](split-protocols.md)
describe the rules, evidence, limitations and other experiment methods.

`scopeatlas evaluate` fits a fresh TF-IDF classifier for each city fold.
`scopeatlas split-evaluate` evaluates a fixed manifest and supports feature
ablations and adaptation learning curves. Folds with insufficient training
classes are reported as unavailable.

Freeze taxonomy and annotation criteria, verify human labels for held-out
cities, inspect leakage evidence and report per-city support. Fit feature
selection, calibration and tuning within training or inner validation data.
Select abstention thresholds without using test records. Random splits are
optimistic comparisons. No benchmark results are currently available.
