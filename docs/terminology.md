# Cross-municipality terminology

The terminology analysis compares canonical permit descriptions and municipal classifications across cities. It produces exploratory evidence for review and does not change taxonomy mappings or source labels.

## Run an analysis

Ingest the relevant sources first. Combine canonical JSONL files with unique record IDs into one input, or use a combined Parquet file.

```sh
uv run scopeatlas ingest austin-construction-permits --limit 1000
uv run scopeatlas ingest chicago-building-permits --limit 1000
cat datasets/processed/austin-construction-permits.jsonl \
    datasets/processed/chicago-building-permits.jsonl > /tmp/permits.jsonl
uv run scopeatlas terminology /tmp/permits.jsonl \
    --output /tmp/terminology.json --min-support 2 --threshold 0.65
```

Without `--output`, the report is printed to standard output. `--limit` controls the number of terms and similarity pairs per category. `--min-support` controls the minimum document count for term and mapping candidates. `--threshold` sets the minimum cosine similarity for pairs.

## Read the report

- `cities` contains document frequencies, distinctive terms compared with the remaining cities, municipal classification distributions and abbreviation candidates. Rates use the number of records in each city as the denominator.
- `scope_classification_comparison` groups municipal labels by text-derived taxonomy scope and city. A record can contribute to multiple scopes.
- `similar_pairs` contains within-city and cross-city neighbors with normalized text, source labels, shared scopes and similarity scores. `clusters` groups the selected neighbor pairs into connected components. A cluster does not imply that every pair in it is similar.
- `mapping_candidates` suggests source-field-to-scope mappings with document support, the source-label denominator and up to five example record IDs and matched source spans. These suggestions use text evidence independently of source labels.
- `potential_inconsistencies` flags source labels associated with multiple text-derived scopes and similar descriptions with differing municipal labels. Different permit conventions or genuinely multi-scope work can explain a flag.

The report records input and configuration fingerprints. At least two cities are needed for cross-city comparisons. Empty descriptions are counted and excluded from similarity search.

## Method and limits

Similarity uses word TF-IDF with curated taxonomy concept tokens and, when enough features and documents exist, latent semantic analysis through truncated singular value decomposition. A fixed seed is used. Smaller inputs fall back to cosine similarity on the original features. Neighbor search is performed separately within and across cities, with up to ten neighbors per record and category. This is an exploratory similarity estimate, not a calibrated probability or proof of equivalent work.

The default dictionary is `pipelines/scopeatlas/terminology.json`. Copy it and pass `--config PATH` to extend scope aliases and abbreviation suggestions. Keep the taxonomy version aligned and increment the dictionary version when changing it. Unknown uppercase tokens are surfaced as candidates, especially in all-capital descriptions. Suggested expansions require review in context.

Text-derived scopes depend on phrase matching and limited negation handling. Validate mappings with human annotations before adoption. The analysis fits its similarity representation on the supplied corpus, so do not use a report built from held-out cities to tune a model evaluated on those cities. Large corpora require sufficient memory and time for neighbor search.

Reports include normalized descriptions and source classifications. Review them for residual personal information and source redistribution restrictions before sharing. See [data source notes](data-sources.md).
