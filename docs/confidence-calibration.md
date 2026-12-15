# Confidence calibration

The rule endpoints return a heuristic `confidence_score` based on phrase evidence. It has no measured relationship to the probability of a correct prediction. The weak-supervision pipeline returns votes and conflicts. For probabilistic predictions, the [evaluation command](evaluation.md) fits calibration on a separate validation partition and reports diagnostics.

## Evaluation protocol

For a probabilistic classifier, reserve human-reviewed calibration data inside each training fold. Fit preprocessing and the classifier without using the held-out municipality. Select the calibration method and abstention thresholds using training-fold data only. Evaluate once on the held-out city and report its support.

Temperature scaling adjusts logits with a positive temperature fitted by minimizing negative log likelihood. Sigmoid calibration fits a logistic mapping from scores to outcomes. Isotonic regression fits a monotonic mapping and needs sufficient calibration examples. For multiclass outputs, document how class probabilities are normalized and how missing classes are handled.

## Reporting

- Expected calibration error compares average confidence with observed accuracy in bins, weighted by bin support. Publish bin boundaries and counts.
- Brier score measures squared probability error. State the binary or multiclass convention used.
- Negative log likelihood penalizes low probability assigned to the true class. State any clipping used for zero probabilities.
- A reliability diagram plots confidence against empirical accuracy. A risk-coverage curve plots error among accepted predictions against the fraction accepted at each threshold.

Report results by city and class where support permits. Include uncalibrated results and uncertainty estimates. Avoid choosing thresholds on the held-out city. The evaluation command can generate reliability and risk-coverage diagrams from supplied predictions.
