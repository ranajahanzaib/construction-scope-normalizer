# Seattle permit dataset card

## Source

- Source ID: `seattle-building-permits`
- Municipality: `seattle-wa`
- Official portal: [76t5-zqzr](https://data.seattle.gov/Permitting/Building-Permits/76t5-zqzr)
- Record unit: building permit records
- Source ID field: `permitnum`
- Description fields: `description`
- Permit type fields: `permitclassmapped`, `permittypemapped`, `permittypedesc`
- Work type fields: None configured
- Date field: `issueddate`
- Schema check recorded in manifest: 2026-12-01

## Access and use

The configured Socrata adapter fetches selected fields and creates canonical records. Run the following to inspect a bounded sample.

```sh
uv run scopeatlas ingest seattle-building-permits --limit 100
```

Portal terms and redistribution conditions require review before sharing source records. The project license does not grant rights over source data. Original descriptions can contain incidental personal information. The processed copy has limited email and phone redaction and requires further review.

## Limitations

Permit records can represent different stages or trades of a project. Source classifications are municipal labels and have not been verified as taxonomy ground truth. Description coverage, duplicates, class balance and temporal coverage depend on the selected snapshot. No research snapshot or measured quality results are published with this card.

## Snapshot record

For each research release, record the retrieval time, query and limit, source terms review, file checksum, row count, date range, missing descriptions, duplicate checks and known exclusions. See the [dataset card template](template.md) and [source notes](../data-sources.md).
