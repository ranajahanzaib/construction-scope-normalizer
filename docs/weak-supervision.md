# Weak supervision

The `weak-label` command generates unreviewed scope candidates from canonical permit records. It keeps municipal classifications and human annotations separate. The default rules live in `pipelines/scopeatlas/weak_supervision.json` and use taxonomy phrase seeds plus municipality-specific crosswalks.

## Run

```sh
uv run scopeatlas weak-label datasets/processed/austin-construction-permits.jsonl \
  --output /tmp/austin-weak.jsonl --report /tmp/austin-weak-report.json
```

The output retains each canonical record and adds a nested `weak_label`. Its status is `labeled`, `conflict`, or `abstained`. Only a labeled record has a scope ID. Votes identify the rule, scope and source evidence. Each result includes the configuration version, configuration hash and taxonomy version. A report is written beside the output by default.

To measure agreement, supply a separate JSONL or Parquet file of approved or adjudicated human annotations with unique record IDs, reviewer IDs and scope IDs (or primary scopes).

```sh
uv run scopeatlas weak-label /tmp/permits.jsonl --output /tmp/weak.jsonl \
  --gold /tmp/reviewed.jsonl --report /tmp/quality.json
```

The report includes coverage, conflict and abstention counts, scope frequencies and rule outcomes. With gold data it also reports matched support, selective accuracy, per-scope precision and recall, and per-rule precision. Recall counts abstentions and conflicts as missed labels. Unmatched gold records are counted separately. These are agreement measurements on the supplied sample, and their reliability depends on its representativeness.

## Configure rules

Copy the default configuration and pass `--config path/to/config.json`. Keep its taxonomy version aligned with the installed taxonomy and assign a new configuration version when changing rules.

- `use_taxonomy_phrases` enables the taxonomy's phrase seeds. Additional `keyword_rules` contain an `id`, `scope_id`, and a list of `phrases`.
- Each `crosswalks` entry contains an `id`, `municipality_id`, `field` (`permit_type` or `work_type`), exact normalized `values`, and a `scope_id`. Structured source classifications are preferred, with pipe-separated canonical fields as a fallback.
- `abstain_phrases` suppress all votes for a matching description. Use these conservatively because a phrase may refer to only one part of a multi-scope permit.

A longer phrase suppresses a shorter phrase contained within it. Distinct scope votes produce a conflict, including disagreements between a crosswalk and a keyword. This conservative single-scope policy sends multi-scope records for review. No matching rule produces an abstention. Rules and crosswalks are candidates for validation and may reflect differences in municipal permit conventions.

The command rejects reviewed records and previous weak outputs as input, and protects human annotation files from being overwritten. Training and evaluation reject records containing weak labels. Human review remains necessary before using labels as ground truth.
