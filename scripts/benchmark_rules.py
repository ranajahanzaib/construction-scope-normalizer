import json
import time

from scopeatlas.core import classify_rules

samples = [
    "Interior alteration of dwelling with new kitchen",
    "Replace existing roof",
    "Install electrical service panel",
    "Demolish detached garage",
    "Addition to existing structure",
]
n = 20000
start = time.perf_counter()
for i in range(n):
    classify_rules(samples[i % len(samples)])
print(
    json.dumps(
        {
            "engine": "python transparent rules",
            "iterations": n,
            "seconds": round(time.perf_counter() - start, 3),
            "synthetic_inputs": "fixed code examples; performance only, not a dataset or accuracy benchmark",
        }
    )
)
