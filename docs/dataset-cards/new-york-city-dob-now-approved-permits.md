# New York City DOB NOW approved permits

## Source

- Source ID: `nyc-dob-now-approved-permits`
- Municipality: `new-york-ny`
- Official source catalog: [DOB Building Applications and Permits](https://www.nyc.gov/site/buildings/dob/building-applications-permits.page)
- Dataset: [DOB NOW: Build Approved Permits, rbx6-tga4](https://data.cityofnewyork.us/Housing-Development/DOB-NOW-Build-Approved-Permits/rbx6-tga4)
- Record unit: a work permit issued through DOB NOW since 2016
- Source ID field: `work_permit`
- Description field: `job_description`
- Permit type field: `work_type`
- Date field: `issued_date`
- Update cursor: Socrata `:updated_at`
- Schema check recorded in manifest: 2026-12-16

The official dataset description excludes electrical, elevator, and limited alteration permits, which have separate datasets. It does not represent every NYC building permit.

## Access and use

```sh
uv run scopeatlas ingest nyc-dob-now-approved-permits --limit 100
```

The adapter selects only the permit identifier, job description, issue date, work type, job filing group, and update timestamp. It does not request applicant or owner fields. Review NYC Open Data terms before redistribution.

## Limitations

The unit is a DOB NOW work permit; one filing can produce multiple permits. Work type is a municipal classification, not verified scope truth. The description may contain incidental personal information and receives only conservative email/phone redaction in the processed text.
