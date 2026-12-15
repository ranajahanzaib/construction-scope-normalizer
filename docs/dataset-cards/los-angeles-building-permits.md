# Los Angeles permit dataset card

## Source

- Source ID: `los-angeles-building-permits`
- Municipality: `los-angeles-ca`
- Official portal: [gwh9-jnip](https://data.lacity.org/City-Infrastructure-Service-Requests/Building-and-Safety-Building-Permits-Submitted-fro/gwh9-jnip)
- Record unit: building permit submissions from 2020 onward; permit records, not necessarily unique projects
- Source ID field: `permit_nbr`
- Description fields: `work_desc`
- Permit type fields: `permit_group`, `permit_type`, `permit_sub_type`
- Work type fields: None configured
- Date field: `issue_date`
- Schema check recorded in manifest: 2026-12-01

## Access and use

The configured Socrata adapter fetches selected fields and creates canonical records. Run the following to inspect a bounded sample.

```sh
uv run scopeatlas ingest los-angeles-building-permits --limit 100
```

Portal terms and redistribution conditions require review before sharing source records. The project license does not grant rights over source data. Original descriptions can contain incidental personal information. The processed copy has limited email and phone redaction and requires further review.

## Limitations

Permit records can represent different stages or trades of a project. Source classifications are municipal labels and have not been verified as taxonomy ground truth. Description coverage, duplicates, class balance and temporal coverage depend on the selected snapshot. No research snapshot or measured quality results are published with this card.

## Snapshot record

For each research release, record the retrieval time, query and limit, source terms review, file checksum, row count, date range, missing descriptions, duplicate checks and known exclusions. See the [dataset card template](template.md) and [source notes](../data-sources.md).
