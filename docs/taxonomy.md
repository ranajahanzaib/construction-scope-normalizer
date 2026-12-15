# Construction taxonomy

The current analytical taxonomy is [1.1.0](../taxonomy/versions/1.1.0.json). It describes construction work for research and review. It makes no claim of compliance with a building code or industry classification standard. The [1.0.0 release](../taxonomy/versions/1.0.0.json) remains available for interpreting historical records.

## Dimensions

| Dimension | Contents | Annotation guidance |
| --- | --- | --- |
| A · Lifecycle | New construction, expansion, alteration, maintenance, replacement, demolition, change of use, site work, administration, mixed and unknown | Record the work phase. Use mixed when distinct phases are supported. |
| B · Scope | Hierarchical building, renovation, structural, envelope, systems, demolition, site, energy and administrative activities | Select every supported activity. Prefer the most specific scope supported by the description. |
| C · Trades | Independent trade labels, including structural steel, drywall, mechanical, excavation, solar and waterproofing | Record each supported trade. A scope can involve several trades. |
| D · Building use | Residential subtypes, commercial, industrial, institutional, education, healthcare, mixed use, infrastructure and accessory structures | Use the most specific stated use. Retain multiple uses when supported. |

Each scope has a stable ID, parent, lifecycle, phrase seeds, aliases, inclusion and exclusion criteria, and examples with decisions and reasons. Dimension definitions carry the same guidance. Use `unknown` when the description cannot support a decision. Examples are illustrative and require contextual review.

The taxonomy supports multiple scopes per record. The current rule classifier selects a primary candidate and returns secondary candidates. Its phrase matches are unreviewed suggestions.

## Schemas and validation

The structural [taxonomy schema](../taxonomy/schemas/taxonomy.schema.json) and [migration schema](../taxonomy/schemas/migration.schema.json) use JSON Schema 2020-12. The Python validator also checks unique IDs, valid parents, hierarchy cycles, lifecycle references, dimension definitions and deprecation targets.

```sh
uv run scopeatlas taxonomy validate
uv run scopeatlas taxonomy validate --version 1.0.0
uv run scopeatlas taxonomy schema
uv run scopeatlas taxonomy schema --kind migration
```

The original 1.0.0 release predates the full schema and receives legacy validation. New releases must satisfy the full schema and reference checks. Schema output is generated from the definitions in `pipelines/scopeatlas/taxonomy_schema.py`.

## Deprecations and migration

Deprecated IDs remain in the release with `replaced_by` targets. New rule suggestions and review submissions use active scopes. The 1.0.0 to 1.1.0 [mapping](../taxonomy/mappings/1.0.0-to-1.1.0.json) covers every source scope. Combined categories and categories whose meaning became more specific require a reviewer decision.

```sh
uv run scopeatlas taxonomy migrate --from-version 1.0.0 --to-version 1.1.0 \
  --scope site.grading_drainage
uv run scopeatlas taxonomy migrate --from-version 1.0.0 --to-version 1.1.0 \
  --scope site.grading_drainage --resolve site.grading_drainage=site.grading,site.drainage
```

For annotation files, supply a separate output and optional resolution file. Each row needs a source taxonomy version, record ID and primary scope (`primary_scope` or `scope_id`), or an insufficient information flag. Secondary scopes are migrated as well.

```sh
uv run scopeatlas taxonomy migrate --from-version 1.0.0 --to-version 1.1.0 \
  --input /tmp/reviewed-v1.jsonl --output /tmp/reviewed-v11.jsonl \
  --resolutions /tmp/resolutions.json
```

The resolution file maps annotation IDs to source scopes and selected target lists. When an annotation ID is absent, use the record ID. For example:

```json
{
  "annotation-123": {
    "site.grading_drainage": ["site.grading"]
  }
}
```

The primary scope must resolve to exactly one target. Secondary scopes may resolve to multiple targets. The command reports unresolved records and exits without writing the output until decisions are supplied. Migrated rows retain the decision history in `taxonomy_migrations`. Keep the original export for provenance. Training and evaluation reject explicitly versioned annotations from a different taxonomy version.

## Extending the taxonomy

Create a new version file and retain stable IDs when their meaning is unchanged. Add parent groups, guidance and examples for new scopes. Mark retired scopes as deprecated with active replacement IDs. Provide a mapping for every scope in the preceding release and require review for ambiguous splits. Update the current version and the version references in the rule configuration and service settings when adopting a release.
