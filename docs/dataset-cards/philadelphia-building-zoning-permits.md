# Philadelphia building and zoning permits

## Source

- Source ID: `philadelphia-building-zoning-permits`
- Municipality: `philadelphia-pa`
- Official catalog: [Licenses and Inspections Building and Zoning Permits](https://opendataphilly.org/datasets/licenses-and-inspections-building-and-zoning-permits/)
- Data API: [City linked permits API](https://cityofphiladelphia.github.io/carto-api-explorer/)
- Record unit: Department of Licenses and Inspections building and zoning permit records; permit types and scope categories vary
- Source ID field: `permitnumber`
- Description fields: `approvedscopeofwork`, `permitdescription`
- Permit type field: `permittype`
- Work type fields: `typeofwork`, `approvedscopeofwork`
- Date field: `permitissuedate`
- Schema check recorded in manifest: 2026-12-16

## Access and use

```sh
uv run scopeatlas ingest philadelphia-building-zoning-permits --limit 100
```

The API query selects permit description, scope, type, issue date, and coordinates. It omits owner and contractor fields. The City catalog says the data are updated daily and links an API and CSV exports. The City of Philadelphia License and its terms apply; review them before publishing data.

## Limitations

This source combines building and zoning permit records; it is not a homogeneous set of building work permits. The selected description and scope fields can be blank or represent different types of work. The source classification is not verified taxonomy truth.
