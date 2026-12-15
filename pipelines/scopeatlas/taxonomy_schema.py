"""Validation and migration for versioned construction taxonomies."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parents[2]
CURRENT_VERSION = "1.1.0"
VERSION_PATTERN = r"^\d+\.\d+\.\d+$"
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")]
Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Version = Annotated[str, Field(pattern=VERSION_PATTERN)]


class Definition(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Example(Definition):
    text: Text
    decision: Literal["include", "exclude"]
    reason: Text


class Guidance(Definition):
    inclusion: Text
    exclusion: Text
    examples: Annotated[list[Example], Field(min_length=2)]

    @model_validator(mode="after")
    def require_decisions(self):
        if {example.decision for example in self.examples} != {"include", "exclude"}:
            raise ValueError("Guidance requires include and exclude examples")
        return self


class Scope(Guidance):
    id: Identifier
    label: Text
    parent: Identifier
    lifecycle: Text
    terms: list[Text]
    aliases: list[Text]
    status: Literal["active", "deprecated"] = "active"
    replaced_by: list[Identifier] = Field(default_factory=list)


class Group(Definition):
    id: Identifier
    label: Text
    parent: Identifier | None = None


class Taxonomy(Definition):
    taxonomy_version: Version
    title: Text
    notice: Text
    lifecycle: Annotated[list[Text], Field(min_length=1)]
    trades: Annotated[list[Text], Field(min_length=1)]
    building_use: Annotated[list[Text], Field(min_length=1)]
    scope_groups: Annotated[list[Group], Field(min_length=1)]
    scopes: Annotated[list[Scope], Field(min_length=1)]
    dimension_guidance: dict[str, Guidance]
    lifecycle_definitions: dict[str, Guidance]
    trade_definitions: dict[str, Guidance]
    building_use_definitions: dict[str, Guidance]

    @model_validator(mode="after")
    def check_references(self):
        for values, definitions in (
            (self.lifecycle, self.lifecycle_definitions),
            (self.trades, self.trade_definitions),
            (self.building_use, self.building_use_definitions),
        ):
            if len(values) != len(set(values)) or set(values) != set(definitions):
                raise ValueError(
                    "Dimension definitions must match unique dimension values"
                )
        if set(self.dimension_guidance) != {
            "lifecycle",
            "scope",
            "trades",
            "building_use",
        }:
            raise ValueError("Guidance is required for all four dimensions")
        nodes = [*self.scope_groups, *self.scopes]
        parents = {node.id: node.parent for node in nodes}
        if len(parents) != len(nodes):
            raise ValueError("Group and scope IDs must be unique")
        for node_id in parents:
            visited = set()
            current = node_id
            while current is not None:
                if current not in parents or current in visited:
                    raise ValueError(f"Invalid parent or hierarchy cycle at {current}")
                visited.add(current)
                current = parents[current]
        scopes = {scope.id: scope for scope in self.scopes}
        if "other.unknown" not in scopes or scopes["other.unknown"].status != "active":
            raise ValueError("An active unknown scope is required")
        for scope in self.scopes:
            if scope.lifecycle not in self.lifecycle:
                raise ValueError(f"Unknown lifecycle for {scope.id}")
            if scope.status == "deprecated":
                if not scope.replaced_by or any(
                    target not in scopes or scopes[target].status != "active"
                    for target in scope.replaced_by
                ):
                    raise ValueError(
                        f"Deprecated scope needs active replacements: {scope.id}"
                    )
            elif scope.replaced_by:
                raise ValueError(f"Active scope cannot have replacements: {scope.id}")
            if {example.decision for example in scope.examples} != {
                "include",
                "exclude",
            }:
                raise ValueError(
                    f"Include and exclude examples required for {scope.id}"
                )
        return self


class MigrationEntry(Definition):
    targets: Annotated[list[Identifier], Field(min_length=1)]
    requires_review: bool
    reason: Text


class Migration(Definition):
    from_version: Version
    to_version: Version
    scopes: dict[Identifier, MigrationEntry]


def schema_document(kind: Literal["taxonomy", "migration"]) -> dict:
    model = Taxonomy if kind == "taxonomy" else Migration
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        **model.model_json_schema(),
    }


def version_path(version: str) -> Path:
    if not re.fullmatch(VERSION_PATTERN, version):
        raise ValueError("Expected a version in major.minor.patch format")
    return ROOT / "taxonomy/versions" / f"{version}.json"


def validate_document(data: dict) -> None:
    if data.get("taxonomy_version") == "1.0.0":
        # The original release predates the full schema and remains readable.
        ids = [scope["id"] for scope in data["scopes"]]
        if len(ids) != len(set(ids)) or "other.unknown" not in ids:
            raise ValueError("Legacy taxonomy requires unique IDs and an unknown scope")
        if any(
            not node.get("label") or not node.get("lifecycle")
            for node in data["scopes"]
        ):
            raise ValueError("Legacy taxonomy contains an incomplete scope")
        return
    Taxonomy.model_validate(data)


def scope_terms(scope: dict) -> list[str]:
    if scope.get("status", "active") != "active":
        return []
    return list(dict.fromkeys([*scope["terms"], *scope.get("aliases", [])]))


def migration_plan(source: dict, target: dict, migration: dict) -> Migration:
    validate_document(source)
    validate_document(target)
    spec = Migration.model_validate(migration)
    if (spec.from_version, spec.to_version) != (
        source["taxonomy_version"],
        target["taxonomy_version"],
    ):
        raise ValueError("Migration versions do not match the supplied taxonomies")
    old_ids = {node["id"] for node in source["scopes"]}
    active_ids = {
        node["id"]
        for node in target["scopes"]
        if node.get("status", "active") == "active"
    }
    if set(spec.scopes) != old_ids:
        raise ValueError("Migration must cover every source scope")
    for key, entry in spec.scopes.items():
        if (
            len(entry.targets) != len(set(entry.targets))
            or not set(entry.targets) <= active_ids
        ):
            raise ValueError(f"Invalid migration targets for {key}")
        if len(entry.targets) > 1 and not entry.requires_review:
            raise ValueError(f"Split scope requires review: {key}")
    return spec


def migrate_scopes(
    source: dict,
    target: dict,
    migration: dict,
    scopes: list[str],
    resolutions: dict[str, list[str]],
) -> dict:
    return _apply_migration(
        migration_plan(source, target, migration), scopes, resolutions
    )


def _apply_migration(
    spec: Migration, scopes: list[str], resolutions: dict[str, list[str]]
) -> dict:
    old_ids = set(spec.scopes)
    if not isinstance(resolutions, dict) or any(
        not isinstance(values, list)
        or not values
        or any(not isinstance(value, str) for value in values)
        or len(values) != len(set(values))
        for values in resolutions.values()
    ):
        raise ValueError("Resolutions must contain unique target lists")
    if not set(scopes) <= old_ids or not set(resolutions) <= set(scopes):
        raise ValueError("Unknown source scope or unused resolution")
    results, unresolved, output = [], [], []
    for scope in dict.fromkeys(scopes):
        entry = spec.scopes[scope]
        chosen = resolutions.get(scope)
        if chosen is not None and (not chosen or not set(chosen) <= set(entry.targets)):
            raise ValueError(f"Resolution must select permitted targets for {scope}")
        if chosen is None and entry.requires_review:
            unresolved.append(scope)
            results.append(
                {
                    "source": scope,
                    "targets": entry.targets,
                    "status": "review_required",
                    "reason": entry.reason,
                }
            )
            continue
        selected = chosen if chosen is not None else entry.targets
        output.extend(selected)
        results.append(
            {
                "source": scope,
                "targets": selected,
                "status": "resolved",
                "reason": entry.reason,
            }
        )
    return {
        "from_version": spec.from_version,
        "to_version": spec.to_version,
        "status": "review_required" if unresolved else "complete",
        "scopes": list(dict.fromkeys(output)),
        "unresolved": unresolved,
        "decisions": results,
    }


def read_version(version: str) -> dict:
    data = json.loads(version_path(version).read_text())
    if data["taxonomy_version"] != version:
        raise ValueError("Taxonomy version does not match its filename")
    validate_document(data)
    return data


def migrate_annotations(
    source: dict,
    target: dict,
    migration: dict,
    records: list[dict],
    resolutions: dict[str, dict[str, list[str]]],
) -> tuple[list[dict], list[dict]]:
    """Migrate annotation rows after resolving ambiguous scopes per record."""
    spec = migration_plan(source, target, migration)
    if not isinstance(resolutions, dict):
        raise ValueError(
            "Annotation resolutions must be an object keyed by annotation ID"
        )
    migrated, unresolved, seen = [], [], set()
    for row in records:
        rid = row.get("record_id")
        key = row.get("annotation_id") or rid
        if (
            not isinstance(rid, str)
            or not rid
            or not isinstance(key, str)
            or not key
            or key in seen
        ):
            raise ValueError(
                "Annotation migration requires unique annotation or record IDs"
            )
        seen.add(key)
        if row.get("taxonomy_version") != source["taxonomy_version"]:
            raise ValueError(f"Source taxonomy version mismatch for {rid}")
        primary = row.get("primary_scope") or row.get("scope_id")
        if primary is not None and not isinstance(primary, str):
            raise ValueError(f"Invalid primary scope for {rid}")
        if (
            row.get("primary_scope")
            and row.get("scope_id")
            and row["primary_scope"] != row["scope_id"]
        ):
            raise ValueError(f"Conflicting primary scope fields for {rid}")
        secondary = row.get("secondary_scopes") or []
        if not isinstance(secondary, list) or any(
            not isinstance(s, str) for s in secondary
        ):
            raise ValueError(f"Invalid secondary scopes for {rid}")
        if not primary and not row.get("insufficient_information"):
            raise ValueError(f"Missing primary scope for {rid}")
        scopes = ([primary] if primary else []) + secondary
        result = _apply_migration(spec, scopes, resolutions.get(key, {}))
        if result["unresolved"]:
            unresolved.append(
                {
                    "record_id": rid,
                    "annotation_key": key,
                    "scopes": result["unresolved"],
                }
            )
            continue
        decisions = {entry["source"]: entry["targets"] for entry in result["decisions"]}
        if primary and len(decisions[primary]) != 1:
            raise ValueError(f"Primary scope needs exactly one target for {rid}")
        new_primary = decisions[primary][0] if primary else None
        updated = {**row, "taxonomy_version": target["taxonomy_version"]}
        for field in ("primary_scope", "scope_id"):
            if field in row:
                updated[field] = new_primary
        if "secondary_scopes" in row:
            updated["secondary_scopes"] = list(
                dict.fromkeys(
                    destination
                    for scope in secondary
                    for destination in decisions[scope]
                    if destination != new_primary
                )
            )
        history = row.get("taxonomy_migrations", [])
        if not isinstance(history, list):
            raise ValueError(f"Invalid migration history for {rid}")
        updated["taxonomy_migrations"] = [
            *history,
            {
                "from_version": source["taxonomy_version"],
                "to_version": target["taxonomy_version"],
                "decisions": result["decisions"],
            },
        ]
        migrated.append(updated)
    if not set(resolutions) <= seen:
        raise ValueError("Resolutions contain unknown annotation keys")
    return migrated, unresolved
