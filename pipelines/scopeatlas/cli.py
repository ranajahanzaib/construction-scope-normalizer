from __future__ import annotations

import argparse
import json
import os
import platform
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import polars as pl

from .core import (
    ROOT,
    city_held_out_folds,
    load_taxonomy,
)
from .ingest import ingest, sources
from .preprocessing import normalize_with_offsets
from .splits import FEATURE_SETS, build_manifest, write_immutable


def rows(path: Path):
    if path.suffix == ".parquet":
        return pl.read_parquet(path).to_dicts()
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def rows_from_dataset() -> list[dict]:
    data_path = Path(os.getenv("SCOPEATLAS_DATA", ROOT / "datasets/processed"))
    if data_path.is_file():
        return rows(data_path)
    found = []
    if data_path.is_dir():
        for file in sorted([*data_path.glob("*.jsonl"), *data_path.glob("*.parquet")]):
            found.extend(rows(file))
    return found


def write_rows(path: Path, data: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".parquet":
        pl.DataFrame(data).write_parquet(path)
    else:
        with path.open("w") as f:
            for row in data:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    p = argparse.ArgumentParser(
        prog="scopeatlas", description="Construction permit research workflows"
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sources", help="list configured official portal datasets")
    taxonomy = sub.add_parser("taxonomy", help="inspect and migrate taxonomy versions")
    taxonomy_ops = taxonomy.add_subparsers(dest="taxonomy_op", required=True)
    validate = taxonomy_ops.add_parser("validate")
    validate.add_argument("--version", default=None)
    validate.add_argument("--from-version", help="also validate the migration from this version")
    schema = taxonomy_ops.add_parser("schema")
    schema.add_argument("--kind", choices=("taxonomy", "migration"), default="taxonomy")
    migrate = taxonomy_ops.add_parser("migrate")
    migrate.add_argument("--from-version", required=True)
    migrate.add_argument("--to-version", required=True)
    migration_input = migrate.add_mutually_exclusive_group(required=True)
    migration_input.add_argument("--scope", action="append")
    migration_input.add_argument("--input", type=Path)
    migrate.add_argument("--output", type=Path)
    migrate.add_argument("--resolve", action="append", default=[], metavar="SOURCE=TARGET[,TARGET]")
    migrate.add_argument("--resolutions", type=Path, help="per-record scope resolutions in JSON")
    i = sub.add_parser("ingest")
    i.add_argument("source")
    i.add_argument("--limit", type=int)
    i.add_argument("--output", type=Path)
    i.add_argument("--input", type=Path, help="import local CSV, JSON, JSONL, or Parquet")
    i.add_argument("--checkpoint", type=Path, help="resume state database path")
    i.add_argument("--page-size", type=int, default=500)
    i.add_argument("--rate-limit", type=float, default=0.15, help="seconds between API pages")
    pr = sub.add_parser("preprocess")
    pr.add_argument("input", type=Path)
    pr.add_argument("--output", type=Path)
    entities = sub.add_parser("entities", help="train or apply construction entity tagging")
    entity_ops = entities.add_subparsers(dest="entity_op", required=True)
    entity_train = entity_ops.add_parser("train")
    entity_train.add_argument("input", type=Path)
    entity_train.add_argument("--output", type=Path, required=True)
    entity_extract = entity_ops.add_parser("extract")
    entity_extract.add_argument("input", type=Path)
    entity_extract.add_argument("--model", type=Path, help="Trusted local token-tagger artifact")
    entity_extract.add_argument("--min-confidence", type=float, default=0.75)
    entity_extract.add_argument("--output", type=Path)
    w = sub.add_parser("weak-label")
    w.add_argument("input", type=Path)
    w.add_argument("--output", type=Path)
    w.add_argument("--config", type=Path, help="versioned weak supervision configuration")
    w.add_argument("--gold", type=Path, help="separate approved human annotations for evaluation")
    w.add_argument("--report", type=Path, help="coverage and optional quality report")
    terminology = sub.add_parser("terminology", help="compare terminology across municipalities")
    terminology.add_argument("input", type=Path)
    terminology.add_argument("--output", type=Path, help="write JSON report instead of stdout")
    terminology.add_argument("--config", type=Path, help="versioned terminology dictionary")
    terminology.add_argument("--limit", type=int, default=50, help="maximum results per category")
    terminology.add_argument("--threshold", type=float, default=0.65, help="minimum cosine similarity")
    terminology.add_argument("--min-support", type=int, default=2, help="minimum document support")
    sp = sub.add_parser("splits")
    sp.add_argument("input", type=Path)
    sp.add_argument("--output", type=Path)
    sp.add_argument("--seed", type=int, default=1729)
    sp.add_argument("--method", choices=("city", "random", "grouped-random", "temporal", "adaptation"), default="city")
    sp.add_argument("--test-fraction", type=float, default=0.2)
    sp.add_argument("--cutoff", help="First test date for temporal splits (YYYY-MM-DD)")
    sp.add_argument("--sampling-seeds", type=int, nargs="+")
    sp.add_argument("--budgets", type=int, nargs="+")
    se = sub.add_parser("split-evaluate", help="evaluate a fixed split and feature ablations")
    se.add_argument("input", type=Path)
    se.add_argument("manifest", type=Path)
    se.add_argument("--features", nargs="+", choices=FEATURE_SETS, default=FEATURE_SETS)
    se.add_argument("--embedding-model", help="Provenance of supplied frozen semantic embeddings")
    se.add_argument("--output", type=Path)
    ep = sub.add_parser(
        "evaluate-predictions", help="calibrate and evaluate fixed predictions"
    )
    ep.add_argument("input", type=Path)
    ep.add_argument(
        "--calibration",
        choices=("none", "temperature", "sigmoid", "isotonic"),
        default="temperature",
    )
    ep.add_argument("--policy", type=Path, help="JSON abstention thresholds")
    ep.add_argument("--held-out-city")
    ep.add_argument("--evaluation-role", choices=("in-domain", "held-out-city", "other"))
    ep.add_argument("--protocol", default="fixed-predictions-v1")
    ep.add_argument("--group-field", default="project_group_id")
    ep.add_argument("--bootstrap-repeats", type=int, default=1000)
    ep.add_argument("--ood-recall", type=float, default=0.95)
    ep.add_argument("--seed", type=int, default=1729)
    ep.add_argument("--in-domain-report", type=Path)
    ep.add_argument("--plot-dir", type=Path)
    ep.add_argument("--output", type=Path)
    export = sub.add_parser("export-onnx", help="export and verify a local ONNX bundle")
    export.add_argument("--family", choices=("classical", "lightgbm", "sentence-transformer"), required=True)
    export.add_argument("--source", type=Path, required=True)
    export.add_argument("--source-format", choices=("joblib", "lightgbm-text", "sentence-directory"))
    export.add_argument("--config", type=Path, required=True)
    export.add_argument("--samples", type=Path, required=True, help="JSON list of parity samples")
    export.add_argument("--head", type=Path, help="Trusted classifier head for a sentence encoder")
    export.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser("verify-onnx", help="verify bundle checksums")
    verify.add_argument("bundle", type=Path)
    predict = sub.add_parser("predict-onnx", help="run a verified bundle on JSON samples")
    predict.add_argument("bundle", type=Path)
    predict.add_argument("samples", type=Path)
    fallback = sub.add_parser("predict-source", help="run a trusted source model")
    fallback.add_argument("--family", choices=("classical", "lightgbm", "sentence-transformer"), required=True)
    fallback.add_argument("--source", type=Path, required=True)
    fallback.add_argument("--source-format", choices=("joblib", "lightgbm-text", "sentence-directory"))
    fallback.add_argument("--config", type=Path, required=True)
    fallback.add_argument("--samples", type=Path, required=True)
    fallback.add_argument("--head", type=Path)
    fallback.add_argument("--bundle", type=Path, help="verify source hashes against this bundle")
    tr = sub.add_parser("train")
    tr.add_argument("annotations", type=Path)
    tr.add_argument(
        "--output", type=Path, default=ROOT / "models/artifacts/tfidf-logreg.joblib"
    )
    family = sub.add_parser("train-family", help="train a model family on a fixed split")
    family.add_argument("annotations", type=Path)
    family.add_argument("manifest", type=Path)
    family.add_argument("--family", choices=("word", "character", "svm", "lightgbm", "sentence", "hybrid"), required=True)
    family.add_argument("--tasks", nargs="+", choices=("scope", "lifecycle", "trades", "building_use"), default=["scope", "lifecycle", "trades", "building_use"])
    family.add_argument("--fold", type=int, default=0)
    family.add_argument("--encoder", type=Path, help="local sentence encoder directory")
    family.add_argument("--threshold", type=float, default=0.5)
    family.add_argument("--output", type=Path, required=True)
    predict_family = sub.add_parser("predict-family", help="predict with a trusted local training bundle")
    predict_family.add_argument("artifact", type=Path)
    predict_family.add_argument("input", type=Path, help="JSONL or Parquet rows with descriptions")
    predict_family.add_argument("--output", type=Path, required=True)
    predict_family.add_argument("--neighbors", type=int, default=0)
    compare = sub.add_parser("compare-families", help="compare reports from the same split")
    compare.add_argument("reports", type=Path, nargs="+")
    ev = sub.add_parser("evaluate")
    ev.add_argument("annotations", type=Path)
    ev.add_argument("--group", default="municipality_id")
    ex = sub.add_parser("export-reviewed")
    ex.add_argument("--output", type=Path)
    ex.add_argument("--version", help="Create or retrieve an immutable dataset snapshot")
    ex.add_argument("--gold", action="store_true", help="Export locked gold records only")
    identities = sub.add_parser("review-identity", help="Manage local reviewer credentials")
    identity_ops = identities.add_subparsers(dest="identity_op", required=True)
    for name in ("issue", "revoke"):
        identity_ops.add_parser(name).add_argument("reviewer_id")
    reg = sub.add_parser("registry", help="manage versioned model artifacts")
    reg.add_argument("--path", type=Path, help="SQLite registry path")
    operations = reg.add_subparsers(dest="operation", required=True)
    register = operations.add_parser("register")
    register.add_argument("manifest", type=Path)
    register.add_argument("--artifact", type=Path, required=True)
    operations.add_parser("list")
    operations.add_parser("active")
    operations.add_parser("history")
    for name in ("show", "verify", "promote", "rollback"):
        operation = operations.add_parser(name)
        operation.add_argument("model_id")
        if name in {"promote", "rollback"}:
            operation.add_argument("--actor", required=True)
            operation.add_argument("--reason", required=True)
    compare = operations.add_parser("compare")
    compare.add_argument("left_id")
    compare.add_argument("right_id")
    args = p.parse_args()
    if args.cmd == "taxonomy":
        from .taxonomy_schema import (
            CURRENT_VERSION,
            migrate_annotations,
            migrate_scopes,
            migration_plan,
            read_version,
            schema_document,
        )
        from .taxonomy_schema import (
            ROOT as TAXONOMY_ROOT,
        )

        try:
            if args.taxonomy_op == "schema":
                result = schema_document(args.kind)
            elif args.taxonomy_op == "validate":
                version = args.version or CURRENT_VERSION
                document = read_version(version)
                result = {"valid": True, "taxonomy_version": document["taxonomy_version"]}
                if args.from_version:
                    source = read_version(args.from_version)
                    path = TAXONOMY_ROOT / "taxonomy/mappings" / f"{args.from_version}-to-{version}.json"
                    migration_plan(source, document, json.loads(path.read_text()))
                    result["migration_from"] = args.from_version
            else:
                source, target = read_version(args.from_version), read_version(args.to_version)
                path = TAXONOMY_ROOT / "taxonomy/mappings" / f"{args.from_version}-to-{args.to_version}.json"
                mapping = json.loads(path.read_text())
                if args.input:
                    if not args.output or args.resolve:
                        raise ValueError("File migration requires --output and uses --resolutions")
                    protected = [args.input, path]
                    if args.resolutions:
                        protected.append(args.resolutions)
                    if args.output.resolve() in {item.resolve() for item in protected}:
                        raise ValueError("Migration output must differ from its inputs")
                    resolutions = json.loads(args.resolutions.read_text()) if args.resolutions else {}
                    migrated, unresolved = migrate_annotations(
                        source, target, mapping, rows(args.input), resolutions
                    )
                    if unresolved:
                        print(json.dumps({"status": "review_required", "records": unresolved}, indent=2))
                        raise SystemExit(2)
                    write_rows(args.output, migrated)
                    result = {"status": "complete", "records": len(migrated), "output": str(args.output)}
                    print(json.dumps(result, indent=2))
                    return
                if args.output or args.resolutions:
                    raise ValueError("--output and --resolutions require --input")
                resolutions = {}
                for resolution in args.resolve:
                    key, separator, value = resolution.partition("=")
                    if not separator or key in resolutions:
                        raise ValueError("Each resolution must have a unique source and targets")
                    resolutions[key] = value.split(",")
                result = migrate_scopes(
                    source, target, mapping, args.scope, resolutions
                )
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise SystemExit(f"Taxonomy operation failed: {error}") from error
        print(json.dumps(result, indent=2))
        return
    if args.cmd == "terminology":
        from .terminology import DEFAULT_CONFIG, analyze, load_config

        config_path = args.config or DEFAULT_CONFIG
        if args.output and args.output.resolve() in {args.input.resolve(), config_path.resolve()}:
            raise SystemExit("Report output must differ from input and configuration.")
        try:
            report = analyze(
                rows(args.input), load_config(config_path), limit=args.limit,
                threshold=args.threshold, min_support=args.min_support,
            )
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise SystemExit(f"Terminology analysis failed: {error}") from error
        output = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(output)
        else:
            print(output, end="")
        return
    if args.cmd == "registry":
        from .model_registry import ModelManifest, Registry

        registry = Registry(args.path)
        try:
            if args.operation == "register":
                result = registry.register(
                    ModelManifest.model_validate_json(args.manifest.read_text()), args.artifact
                )
            elif args.operation == "list":
                result = registry.list_models()
            elif args.operation == "active":
                result = registry.active()
            elif args.operation == "history":
                result = registry.history()
            elif args.operation == "show":
                result = registry.get(args.model_id)
            elif args.operation == "verify":
                result = registry.verify(args.model_id)
            elif args.operation == "compare":
                result = registry.compare(args.left_id, args.right_id)
            elif args.operation == "promote":
                result = registry.promote(args.model_id, args.actor, args.reason)
            else:
                result = registry.rollback(args.model_id, args.actor, args.reason)
        except (OSError, ValueError, sqlite3.Error) as error:
            raise SystemExit(f"Registry operation failed: {error}") from error
        print(json.dumps(result, indent=2))
        return
    if args.cmd == "sources":
        print(json.dumps(sources(), indent=2))
        return
    if args.cmd in ("export-onnx", "verify-onnx", "predict-onnx", "predict-source"):
        from .onnx_export import (
            export_bundle,
            predict_bundle,
            predict_source,
            verify_bundle,
        )

        try:
            if args.cmd == "export-onnx":
                result = export_bundle(
                    args.source, args.output, args.family,
                    json.loads(args.config.read_text()), json.loads(args.samples.read_text()),
                    source_format=args.source_format, head=args.head,
                )
            elif args.cmd == "verify-onnx":
                result = verify_bundle(args.bundle)
            else:
                if args.cmd == "predict-source":
                    result = predict_source(
                        args.source, args.family, json.loads(args.config.read_text()),
                        json.loads(args.samples.read_text()), source_format=args.source_format,
                        head=args.head, bundle=args.bundle,
                    )
                else:
                    result = predict_bundle(args.bundle, json.loads(args.samples.read_text()))
                result = {k: v.tolist() if hasattr(v, "tolist") else v for k, v in result.items()}
            print(json.dumps(result, indent=2))
        except (ImportError, OSError, ValueError, RuntimeError) as exc:
            p.error(f"ONNX operation failed: {exc}. See docs/onnx-export.md for dependencies and fallback.")
        return
    if args.cmd == "review-identity":
        from .review_workflow import WorkflowError, issue_credential, revoke_credential

        try:
            if args.identity_op == "issue":
                print(issue_credential(args.reviewer_id))
            else:
                revoke_credential(args.reviewer_id)
                print("Credential revoked")
        except WorkflowError as exc:
            p.error(str(exc))
        return
    if args.cmd == "export-reviewed":
        from .review_store import legacy_export
        from .review_workflow import WorkflowError, export_jsonl, snapshot_export

        if args.gold and not args.version:
            p.error("--gold requires --version")
        if args.version:
            if args.output and args.output.suffix != ".jsonl":
                p.error("Versioned exports require a .jsonl output")
            try:
                document = snapshot_export(args.version, rows_from_dataset(), args.gold)
                kind = "gold" if args.gold else "training"
                out = args.output or ROOT / f"datasets/annotations/{args.version}-{kind}.jsonl"
                content = export_jsonl(document["items"])
                out.parent.mkdir(parents=True, exist_ok=True)
                if out.exists() and out.read_text(encoding="utf-8") != content:
                    p.error(f"Refusing to overwrite existing export: {out}")
                if not out.exists():
                    with out.open("x", encoding="utf-8", newline="\n") as handle:
                        handle.write(content)
                write_immutable(out.with_suffix(".manifest.json"), document["manifest"])
                print(f"Exported {len(document['items'])} records to {out}")
            except (WorkflowError, ValueError) as exc:
                p.error(str(exc))
            return

        records = {r.get("record_id"): r for r in rows_from_dataset()}
        exported = []
        for annotation in legacy_export():
            permit = records.get(annotation["record_id"])
            if not permit:
                continue
            exported.append(
                {
                    **annotation,
                    "description": permit.get("processed_description", ""),
                    "scope_id": annotation["primary_scope"],
                    "municipality_id": permit.get("municipality_id", "unknown"),
                }
            )
        out = args.output or ROOT / "datasets/annotations/approved.jsonl"
        write_rows(out, exported)
        print(f"Exported {len(exported)} approved annotations to {out}")
        return
    if args.cmd == "ingest":
        out = args.output or ROOT / "datasets/processed" / f"{args.source}.jsonl"
        print(f"Wrote {ingest(args.source, out, args.limit)} records to {out}")
        return
    if args.cmd == "weak-label":
        from .weak_supervision import (
            DEFAULT_CONFIG,
            WeakSupervisor,
            label_records,
            labeling_report,
            load_config,
        )

        out = args.output or args.input.with_name(args.input.stem + "-weak-labelled.jsonl")
        report_path = args.report or out.with_suffix(".report.json")
        config_path = args.config or DEFAULT_CONFIG
        paths = [args.input, out, report_path, config_path]
        if args.gold:
            paths.append(args.gold)
        if len({path.resolve() for path in paths}) != len(paths):
            raise SystemExit("Input, output, report, configuration and gold paths must be distinct.")
        for target in (out, report_path):
            if (
                target.is_file()
                and target.suffix in {".jsonl", ".parquet"}
                and any("annotation_status" in row or "reviewer_id" in row for row in rows(target))
            ):
                raise SystemExit("Refusing to overwrite human annotations.")
        try:
            supervisor = WeakSupervisor(load_config(config_path))
            data = label_records(rows(args.input), supervisor)
            report = labeling_report(data, rows(args.gold) if args.gold else None)
        except (ValueError, KeyError, TypeError) as error:
            raise SystemExit(f"Weak labeling failed: {error}") from error
        write_rows(out, data)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2) + "\n")
        print(f"Wrote {len(data)} weakly labeled records to {out}; report to {report_path}")
        return
    if args.cmd == "entities":
        import joblib

        from .core import extract_entities
        from .entity_tagger import EntityTagger

        data = rows(args.input)
        try:
            if args.entity_op == "train":
                model = EntityTagger().fit(data)
                args.output.parent.mkdir(parents=True, exist_ok=True)
                joblib.dump(model, args.output)
                print(f"Wrote token tagger to {args.output}")
            else:
                model = joblib.load(args.model) if args.model else None
                if model is not None and (
                    not isinstance(model, EntityTagger) or model.format_version != 1
                ):
                    raise ValueError("Unsupported entity tagger artifact")
                results = []
                for row in data:
                    text = (row.get("text") or row.get("original_description")
                            or row.get("description") or row.get("processed_description"))
                    if not isinstance(text, str):
                        raise TypeError("Each record requires source text")
                    results.append({
                        **row,
                        "extracted_entities": extract_entities(
                            text, token_model=model, min_confidence=args.min_confidence
                        ),
                    })
                if args.output:
                    write_rows(args.output, results)
                    print(f"Wrote {len(results)} records to {args.output}")
                else:
                    for row in results:
                        print(json.dumps(row, ensure_ascii=False))
        except (ValueError, TypeError, KeyError) as exc:
            p.error(str(exc))
        return
    if args.cmd == "preprocess":
        data = rows(args.input)
        out = args.output or args.input.with_name(
            args.input.stem
            + "-processed"
            + ".jsonl"
        )
        for r in data:
            normalized = normalize_with_offsets(
                r.get("original_description") or r.get("description") or ""
            )
            r["processed_description"] = normalized["text"]
            r["normalization"] = {key: value for key, value in normalized.items() if key != "text"}
        write_rows(out, data)
        print(f"Wrote {len(data)} records to {out}")
        return
    if args.cmd == "splits":
        data = rows(args.input)
        out = args.output or ROOT / f"datasets/splits/{args.method}-{args.seed}.json"
        try:
            split = build_manifest(data, args.method, args.seed, test_fraction=args.test_fraction,
                                   cutoff=args.cutoff, seeds=args.sampling_seeds, budgets=args.budgets)
            write_immutable(out, split)
        except ValueError as exc:
            p.error(str(exc))
        print(f"Wrote {len(split['folds'])} folds to {out}")
        return
    if args.cmd == "evaluate-predictions":
        from .evaluation import AbstentionPolicy, evaluate_predictions
        from .evaluation_metrics import generalization_gap
        from .evaluation_plots import write_calibration_plots

        try:
            policy = (
                AbstentionPolicy(**json.loads(args.policy.read_text()))
                if args.policy else AbstentionPolicy()
            )
            report = evaluate_predictions(
                rows(args.input),
                calibration=args.calibration,
                policy=policy,
                held_out_city=args.held_out_city,
                evaluation_role=args.evaluation_role,
                protocol=args.protocol,
                group_field=args.group_field,
                bootstrap_repeats=args.bootstrap_repeats,
                ood_recall=args.ood_recall,
                seed=args.seed,
            )
            if args.in_domain_report:
                report["generalization_gap"] = generalization_gap(
                    json.loads(args.in_domain_report.read_text()), report
                )
            if args.plot_dir:
                write_calibration_plots(report, args.plot_dir)
            if args.output:
                write_immutable(args.output, report)
                print(f"Wrote evaluation to {args.output}")
            else:
                print(json.dumps(report, indent=2))
        except (ValueError, TypeError) as exc:
            p.error(str(exc))
        return
    if args.cmd == "split-evaluate":
        from .split_evaluation import evaluate_manifest

        try:
            report = evaluate_manifest(rows(args.input), json.loads(args.manifest.read_text()),
                                       args.features, args.embedding_model)
        except ValueError as exc:
            p.error(str(exc))
        if args.output:
            write_immutable(args.output, report)
            print(f"Wrote evaluation to {args.output}")
        else:
            print(json.dumps(report, indent=2))
        return
    if args.cmd == "train-family":
        import joblib

        from .training import train_family

        report_path = args.output.with_suffix(".json")
        if args.output == report_path or args.output.resolve() in {
            args.annotations.resolve(), args.manifest.resolve()
        } or report_path.resolve() in {args.annotations.resolve(), args.manifest.resolve()}:
            raise SystemExit("Artifact and report paths must differ from the inputs")
        try:
            bundle = train_family(rows(args.annotations), json.loads(args.manifest.read_text()),
                                  fold=args.fold, family=args.family, tasks=args.tasks,
                                  encoder_path=args.encoder, threshold=args.threshold)
        except (ValueError, ImportError) as exc:
            raise SystemExit(str(exc)) from exc
        args.output.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(bundle, args.output)
        report_path.write_text(json.dumps(bundle.metadata, indent=2) + "\n")
        print(f"Wrote {args.output} and {report_path}")
        return
    if args.cmd == "predict-family":
        import joblib

        from .training import description

        if args.neighbors < 0 or args.output.resolve() in {args.artifact.resolve(), args.input.resolve()}:
            raise SystemExit("Neighbors must be nonnegative and output must differ from inputs")
        bundle = joblib.load(args.artifact)
        texts = [description(row) for row in rows(args.input)]
        if not texts or any(not text.strip() for text in texts):
            raise SystemExit("Prediction requires nonempty descriptions")
        try:
            predictions = bundle.predict(texts, neighbors=args.neighbors)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        write_rows(args.output, predictions)
        return
    if args.cmd == "compare-families":
        reports = [json.loads(path.read_text()) for path in args.reports]
        keys = ("dataset_sha256", "manifest_sha256", "taxonomy_version", "fold", "split_method", "tasks", "threshold")
        if any(any(report.get(key) != reports[0].get(key) for key in keys) for report in reports[1:]):
            raise SystemExit("Reports must use the same dataset, fold, tasks and threshold")
        if len({r["family"] for r in reports}) != len(reports):
            raise SystemExit("Supply one report per family")
        print(json.dumps({"split": {key: reports[0][key] for key in keys},
                          "families": {r["family"]: r["evaluation"] for r in reports}}, indent=2))
        return
    if args.cmd in ("train", "evaluate"):
        data = rows(args.annotations)
        if any("weak_label" in row for row in data):
            raise SystemExit("Weak labels cannot be used as approved human annotations.")
        current_taxonomy = load_taxonomy()["taxonomy_version"]
        if any(row.get("taxonomy_version", current_taxonomy) != current_taxonomy for row in data):
            raise SystemExit("Annotation taxonomy differs from the current version; migrate annotations first.")
        data = [
            r
            for r in data
            if r.get("annotation_status") == "approved"
            and r.get("scope_id")
            and r.get("description")
        ]
        if len(data) < 2:
            raise SystemExit(
                "Need at least two approved human annotations with description and scope_id; weak labels are not accepted as ground truth."
            )
        if args.cmd == "train":
            import joblib
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.linear_model import LogisticRegression
            from sklearn.pipeline import Pipeline

            model = Pipeline(
                [
                    (
                        "tfidf",
                        TfidfVectorizer(
                            ngram_range=(1, 2),
                            min_df=1,
                            strip_accents="unicode",
                            sublinear_tf=True,
                        ),
                    ),
                    (
                        "classifier",
                        LogisticRegression(
                            max_iter=1000, class_weight="balanced", random_state=1729
                        ),
                    ),
                ]
            )
            model.fit([r["description"] for r in data], [r["scope_id"] for r in data])
            args.output.parent.mkdir(parents=True, exist_ok=True)
            joblib.dump(model, args.output)
            meta = {
                "artifact": str(args.output),
                "labels": "approved human annotations",
                "n_records": len(data),
                "taxonomy_version": load_taxonomy()["taxonomy_version"],
                "random_seed": 1729,
                "python": platform.python_version(),
                "trained_at": datetime.now(UTC).isoformat(),
            }
            args.output.with_suffix(".json").write_text(json.dumps(meta, indent=2))
            print(json.dumps(meta, indent=2))
            return
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.metrics import classification_report, f1_score
        from sklearn.pipeline import make_pipeline

        from .evaluation_metrics import calibration_metrics, classification_metrics

        fold_records = [
            {**row, "municipality_id": row.get(args.group, "unknown")}
            for row in data
        ]
        folds = city_held_out_folds(fold_records)
        if len(folds) < 2:
            raise SystemExit(
                "Cross-city evaluation requires at least two municipalities with approved annotations."
            )
        indexed = {row["record_id"]: row for row in fold_records}
        evaluated = []
        probabilities = []
        classes = sorted({r["scope_id"] for r in data})
        fold_reports = []
        for fold in folds:
            train_rows = [indexed[rid] for rid in fold["train_record_ids"]]
            test_rows = [indexed[rid] for rid in fold["test_record_ids"]]
            labels = {row["scope_id"] for row in train_rows}
            if len(labels) < 2 or not test_rows:
                fold_reports.append({
                    "municipality": fold["held_out_municipality"],
                    "status": "unavailable",
                    "reason": "fold has fewer than two training classes or no test rows",
                    "train_n": len(train_rows),
                    "test_n": len(test_rows),
                    "excluded_overlap_n": len(fold["excluded_overlap_record_ids"]),
                })
                continue
            model = make_pipeline(
                TfidfVectorizer(ngram_range=(1, 2), min_df=1),
                LogisticRegression(
                    max_iter=1000, class_weight="balanced", random_state=1729
                ),
            )
            model.fit(
                [row["description"] for row in train_rows],
                [row["scope_id"] for row in train_rows],
            )
            predictions = model.predict([row["description"] for row in test_rows])
            fold_probabilities = model.predict_proba([row["description"] for row in test_rows])
            fold_index = {c: i for i, c in enumerate(model.classes_)}
            probabilities.extend(
                [float(p[fold_index[c]]) if c in fold_index else 0.0 for c in classes]
                for p in fold_probabilities
            )
            for row, prediction in zip(test_rows, predictions, strict=True):
                evaluated.append((row, prediction))
            fold_reports.append({
                "municipality": fold["held_out_municipality"],
                "status": "evaluated",
                "train_n": len(train_rows),
                "test_n": len(test_rows),
                "excluded_overlap_n": len(fold["excluded_overlap_record_ids"]),
                "macro_f1": f1_score(
                    [row["scope_id"] for row in test_rows], predictions,
                    average="macro", zero_division=0,
                ),
            })
        if not evaluated:
            raise SystemExit("No city fold had enough training data for evaluation.")
        truth = [row["scope_id"] for row, _ in evaluated]
        pred = [prediction for _, prediction in evaluated]
        report = classification_report(truth, pred, output_dict=True, zero_division=0)
        taxonomy = load_taxonomy()
        parents = {
            x["id"]: x.get("parent")
            for x in [*taxonomy["scope_groups"], *taxonomy["scopes"]]
        }
        print(
            json.dumps(
                {
                    "evaluation": "group-held-out cross-validation",
                    "group_field": args.group,
                    "macro_f1": f1_score(truth, pred, average="macro", zero_division=0),
                    "n": len(data),
                    "evaluated_n": len(evaluated),
                    "city_folds": fold_reports,
                    "metrics": report,
                    "classification": classification_metrics(
                        [[x] for x in truth], [[x] for x in pred], classes, parents
                    ),
                    "raw_calibration": calibration_metrics(probabilities, truth, classes),
                },
                indent=2,
            )
        )
        return
