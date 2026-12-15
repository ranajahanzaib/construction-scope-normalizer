# Inference optimization

The Python and Rust endpoints each run deterministic phrase rules. Their matching behavior and scores can differ. The Go gateway forwards classification requests to Rust. The trained Python baseline is saved separately and has no serving endpoint.

## Measure the current rule path

```sh
make benchmark-inference
```

This runs 20,000 Python classifications over a fixed set of synthetic descriptions and prints elapsed seconds. It measures in-process rule execution only. It does not measure HTTP latency, throughput under concurrency, model quality or Rust performance.

To compare changes, record the commit, Python version, hardware, input sizes and iteration count. Run several repetitions on the same machine. For service measurements, also record request concurrency, payload size, warm-up, latency percentiles, error rate and resource use. Test representative sanitized descriptions and verify output parity against a fixed expected set when changing matching logic.

## Optimization options

Profile before changing the implementation. Taxonomy loading and repeated phrase matching are possible costs to inspect. Cache immutable taxonomy data only with an explicit invalidation strategy when versions change. Bound request sizes and compare memory use as well as latency. Preserve evidence and abstention behavior in regression tests.

The repository does not include an ONNX export or a trained-model serving path. Any future export should bundle preprocessing, tokenizer and threshold metadata with checksums, compare predictions with the original model on a fixed evaluation set, and retain a fallback for unsupported operators. Record results in a [model card](model-cards/classifier-template.md). No performance gain is claimed without measurement.
