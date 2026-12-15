"""Create and verify local ONNX bundles for supported classifiers and encoders."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unicodedata
from copy import deepcopy
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

SOURCE_FORMATS = {
    "classical": (None, "joblib"),
    "lightgbm": (None, "joblib", "lightgbm-text"),
    "sentence-transformer": (None, "sentence-directory"),
}


class ExportConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    model_id: str = Field(min_length=1, max_length=200)
    model_version: str = Field(min_length=1, max_length=200)
    taxonomy_version: str = Field(min_length=1, max_length=100)
    input_kind: Literal["text", "float"] = "text"
    feature_names: list[str] = Field(default_factory=list)
    class_labels: list[str | int] = Field(default_factory=list)
    preprocessing: dict[str, Any] = Field(default_factory=dict)
    thresholds: dict[str, float] = Field(default_factory=dict)
    atol: float = Field(default=1e-4, gt=0, le=0.1)
    rtol: float = Field(default=1e-3, gt=0, le=0.1)

    @model_validator(mode="after")
    def validate_features(self):
        if self.input_kind == "float" and (
            not self.feature_names
            or len(set(self.feature_names)) != len(self.feature_names)
            or any(not name.strip() for name in self.feature_names)
        ):
            raise ValueError(
                "Numeric inputs require distinct feature names in training order"
            )
        if any(not 0 <= value <= 1 for value in self.thresholds.values()):
            raise ValueError("Thresholds must be in [0, 1]")
        if len(set(self.class_labels)) != len(self.class_labels):
            raise ValueError("Class labels must be unique")
        return self


def _json(path, value):
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_hash(path):
    if path.is_symlink():
        raise ValueError("Source artifacts must not be symbolic links")
    if path.is_file():
        return file_hash(path)
    if not path.is_dir():
        raise ValueError("Source artifact does not exist")
    files = sorted(path.rglob("*"))
    if any(p.is_symlink() for p in files):
        raise ValueError("Source directories must not contain symbolic links")
    digest = hashlib.sha256()
    for file in files:
        if file.is_file():
            digest.update(
                (
                    file.relative_to(path).as_posix() + "\0" + file_hash(file) + "\n"
                ).encode()
            )
    return digest.hexdigest()


def _plain(values):
    return [v.item() if isinstance(v, np.generic) else v for v in values]


def _inputs(samples, kind, feature_names):
    if not isinstance(samples, list) or not samples:
        raise ValueError("Provide a nonempty JSON sample list for parity verification")
    if kind == "text":
        if not all(isinstance(x, str) for x in samples):
            raise ValueError("Text samples must be strings")
        return np.asarray(samples, dtype=object).reshape(-1, 1)
    x = np.asarray(samples, dtype=np.float32)
    if x.ndim != 2 or x.shape[1] != len(feature_names) or not np.isfinite(x).all():
        raise ValueError(
            "Numeric samples must match the declared finite feature vector"
        )
    return x


def _session(path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    return ort.InferenceSession(
        str(path), sess_options=options, providers=["CPUExecutionProvider"]
    )


def _classifier_export(model, path, kind, width, family):
    text_normalization = None
    if family == "lightgbm":
        from onnxmltools import convert_lightgbm
        from onnxmltools.convert.common.data_types import FloatTensorType

        graph = convert_lightgbm(
            model,
            initial_types=[("features", FloatTensorType([None, width]))],
            target_opset=15,
            zipmap=False,
        )
    else:
        from skl2onnx import convert_sklearn
        from skl2onnx.common.data_types import FloatTensorType, StringTensorType
        from sklearn.ensemble import (
            ExtraTreesClassifier,
            HistGradientBoostingClassifier,
            RandomForestClassifier,
        )
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import Pipeline

        classifier = model.steps[-1][1] if isinstance(model, Pipeline) else model
        if not isinstance(
            classifier,
            (
                LogisticRegression,
                RandomForestClassifier,
                ExtraTreesClassifier,
                HistGradientBoostingClassifier,
            ),
        ):
            raise ValueError(
                "Unsupported classical classifier; use a supported probabilistic classifier"
            )
        if isinstance(model, Pipeline) and isinstance(
            model.steps[0][1], TfidfVectorizer
        ):
            model = deepcopy(model)
            vectorizer = model.steps[0][1]
            classifier = model.steps[-1][1]
            if vectorizer.strip_accents not in (None, "ascii", "unicode"):
                raise ValueError(
                    "Custom accent handling requires the source inference path"
                )
            text_normalization = {
                "lowercase": bool(vectorizer.lowercase),
                "strip_accents": vectorizer.strip_accents,
                "sublinear_tf": bool(vectorizer.sublinear_tf),
            }
            vectorizer.lowercase = False
            vectorizer.strip_accents = None
            vectorizer.sublinear_tf = False
        input_type = (
            StringTensorType([None, 1])
            if kind == "text"
            else FloatTensorType([None, width])
        )
        graph = convert_sklearn(
            model,
            initial_types=[("input", input_type)],
            options={id(classifier): {"zipmap": False}},
            target_opset=15,
        )
        if text_normalization and text_normalization["sublinear_tf"]:
            _add_sublinear_tf(graph)
    path.write_bytes(graph.SerializeToString())
    return text_normalization


def _add_sublinear_tf(graph):
    """Apply sklearn's 1 + log(tf) only to nonzero counts."""
    from onnx import helper, numpy_helper

    nodes = list(graph.graph.node)
    matches = [i for i, node in enumerate(nodes) if node.op_type == "TfIdfVectorizer"]
    if len(matches) != 1:
        raise ValueError("Cannot locate the term-frequency operator")
    index = matches[0]
    original = nodes[index].output[0]
    prefix = "scopeatlas_sublinear_"
    used = {value for node in nodes for value in (*node.input, *node.output)}
    while any(name.startswith(prefix) for name in used):
        prefix += "_"
    one, safe, logged, sign, result = (
        prefix + s for s in ("one", "safe", "log", "sign", "result")
    )
    graph.graph.initializer.append(
        numpy_helper.from_array(np.array(1, dtype=np.float32), one)
    )
    for node in nodes[index + 1 :]:
        for i, value in enumerate(node.input):
            if value == original:
                node.input[i] = result
    extra = [
        helper.make_node("Max", [original, one], [safe]),
        helper.make_node("Log", [safe], [logged]),
        helper.make_node("Sign", [original], [sign]),
        helper.make_node("Add", [logged, sign], [result]),
    ]
    del graph.graph.node[:]
    graph.graph.node.extend(nodes[: index + 1] + extra + nodes[index + 1 :])


def _normalize_text(samples, spec):
    if spec["lowercase"]:
        samples = [s.lower() for s in samples]
    accents = spec["strip_accents"]
    if accents:
        samples = [unicodedata.normalize("NFKD", s) for s in samples]
        if accents == "ascii":
            samples = [s.encode("ascii", "ignore").decode("ascii") for s in samples]
        else:
            samples = [
                "".join(c for c in s if not unicodedata.combining(c)) for s in samples
            ]
    return samples


def _classifier_output(session, x, classes, native=False):
    outputs = session.run(None, {session.get_inputs()[0].name: x})
    labels, probabilities = None, None
    for value in outputs:
        arr = np.asarray(value)
        if (
            arr.ndim == 2
            and arr.shape[0] == len(x)
            and arr.shape[1] in (1, len(classes))
        ):
            probabilities = arr.astype(float)
        elif arr.ndim == 1 and len(arr) == len(x):
            if native and np.issubdtype(arr.dtype, np.floating):
                probabilities = arr.astype(float).reshape(-1, 1)
            else:
                labels = _plain(arr)
    if probabilities is None:
        raise ValueError("Exported classifier has no probability output")
    if probabilities.shape[1] == 1 and len(classes) == 2:
        probabilities = np.column_stack((1 - probabilities[:, 0], probabilities[:, 0]))
    if probabilities.shape[1] != len(classes):
        raise ValueError("Probability columns do not match class ordering")
    if labels is None or native:
        labels = [classes[i] for i in probabilities.argmax(axis=1)]
    return {"labels": labels, "probabilities": probabilities}


def _reference_classifier(model, x, classes, native=False):
    if native:
        p = np.asarray(model.predict(x), dtype=float)
        if p.ndim == 1:
            p = np.column_stack((1 - p, p))
        return {"labels": [classes[i] for i in p.argmax(axis=1)], "probabilities": p}
    inputs = x[:, 0] if x.dtype == object else x
    result = {"labels": _plain(model.predict(inputs))}
    if hasattr(model, "predict_proba"):
        result["probabilities"] = np.asarray(model.predict_proba(inputs), dtype=float)
    return result


def _assert_parity(actual, expected, config):
    if "labels" in expected and actual["labels"] != expected["labels"]:
        raise ValueError("ONNX labels differ from the source model")
    key = "embeddings" if "embeddings" in expected else "probabilities"
    a, b = np.asarray(actual[key]), np.asarray(expected[key])
    if (
        a.shape != b.shape
        or not np.isfinite(a).all()
        or not np.allclose(a, b, atol=config.atol, rtol=config.rtol)
    ):
        raise ValueError(f"ONNX {key} differ from the source model")
    return float(np.max(np.abs(a - b))) if a.size else 0.0


def _sentence_export(source, samples, directory):
    import torch
    from sentence_transformers import SentenceTransformer

    if not source.is_dir() or not all(isinstance(s, str) for s in samples):
        raise ValueError(
            "Sentence export requires a local model directory and text samples"
        )
    model = SentenceTransformer(
        str(source), local_files_only=True, trust_remote_code=False, device="cpu"
    )
    model.eval()
    if getattr(model, "default_prompt_name", None) or getattr(
        model, "truncate_dim", None
    ):
        raise ValueError(
            "Prompted or dimension-truncated encoders require the source inference path"
        )
    first = model[0]
    tokenizer = getattr(first, "tokenizer", None)
    if tokenizer is None or not getattr(tokenizer, "is_fast", False):
        raise ValueError("A fast tokenizer is required for a portable tokenizer bundle")
    features = model.tokenize(samples[:2])
    names = [
        k for k in ("input_ids", "attention_mask", "token_type_ids") if k in features
    ]
    if not {"input_ids", "attention_mask"} <= set(names):
        raise ValueError("Unsupported tokenizer input layout")

    class Encoder(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.encoder = model

        def forward(self, *args):
            return self.encoder(dict(zip(names, args, strict=True)))[
                "sentence_embedding"
            ]

    tokenizer.backend_tokenizer.save(str(directory / "tokenizer.json"))
    info = {
        "inputs": names,
        "max_length": int(model.max_seq_length),
        "padding_side": tokenizer.padding_side,
        "truncation_side": tokenizer.truncation_side,
        "pad_id": tokenizer.pad_token_id,
        "pad_token": tokenizer.pad_token,
        "pad_type_id": tokenizer.pad_token_type_id,
        "strip": True,
        "lowercase": bool(getattr(first, "do_lower_case", False)),
    }
    if info["pad_id"] is None or info["pad_token"] is None:
        raise ValueError("Tokenizer must define a padding token")
    dynamic = {name: {0: "batch", 1: "sequence"} for name in names}
    dynamic["sentence_embedding"] = {0: "batch"}
    torch.onnx.export(
        Encoder(),
        tuple(features[n].cpu() for n in names),
        str(directory / "model.onnx"),
        input_names=names,
        output_names=["sentence_embedding"],
        dynamic_axes=dynamic,
        opset_version=17,
        dynamo=False,
    )
    expected = model.encode(
        samples,
        convert_to_numpy=True,
        normalize_embeddings=False,
        show_progress_bar=False,
    )
    return info, np.asarray(expected)


def _tokenize(directory, info, samples):
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
    tokenizer.enable_truncation(
        max_length=info["max_length"], direction=info["truncation_side"]
    )
    tokenizer.enable_padding(
        direction=info["padding_side"],
        pad_id=info["pad_id"],
        pad_token=info["pad_token"],
        pad_type_id=info["pad_type_id"],
    )
    texts = [s.strip() if info["strip"] else s for s in samples]
    if info["lowercase"]:
        texts = [s.lower() for s in texts]
    encoded = tokenizer.encode_batch(texts)
    fields = {
        "input_ids": "ids",
        "attention_mask": "attention_mask",
        "token_type_ids": "type_ids",
    }
    return {
        name: np.asarray([getattr(e, fields[name]) for e in encoded], dtype=np.int64)
        for name in info["inputs"]
    }


def verify_bundle(directory):
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1:
        raise ValueError("Unsupported bundle version")
    root = directory.resolve()
    for name, expected in manifest["files"].items():
        path = (directory / name).resolve()
        if (
            not path.is_relative_to(root)
            or not path.is_file()
            or file_hash(path) != expected
        ):
            raise ValueError(f"Bundle checksum mismatch: {name}")
    required = {"model.onnx", "preprocessing.json", "thresholds.json"}
    if manifest["family"] == "sentence-transformer":
        required.add("tokenizer.json")
    if manifest.get("head"):
        required.add("head.onnx")
    if not required <= manifest["files"].keys():
        raise ValueError("Bundle manifest omits required files")
    return manifest


def predict_bundle(directory, samples, *, verify=True):
    directory = Path(directory)
    manifest = (
        verify_bundle(directory)
        if verify
        else json.loads((directory / "manifest.json").read_text())
    )
    spec = manifest["input"]
    x = _inputs(samples, spec["kind"], spec["feature_names"])
    if manifest.get("text_normalization"):
        x = _inputs(
            _normalize_text(samples, manifest["text_normalization"]), "text", []
        )
    session = _session(directory / "model.onnx")
    if manifest["family"] == "sentence-transformer":
        feed = _tokenize(directory, manifest["tokenizer"], samples)
        required = {i.name for i in session.get_inputs()}
        embeddings = np.asarray(
            session.run(None, {k: v for k, v in feed.items() if k in required})[0]
        )
        result = {"embeddings": embeddings}
        if manifest.get("head"):
            result.update(
                _classifier_output(
                    _session(directory / "head.onnx"),
                    embeddings.astype(np.float32),
                    manifest["classes"],
                )
            )
        return result
    return _classifier_output(
        session, x, manifest["classes"], manifest.get("native_lightgbm", False)
    )


def predict_source(
    source, family, config, samples, *, source_format=None, head=None, bundle=None
):
    """Run a trusted source model as an explicit fallback."""
    source = Path(source)
    config = (
        config
        if isinstance(config, ExportConfig)
        else ExportConfig.model_validate(config)
    )
    x = _inputs(samples, config.input_kind, config.feature_names)
    digest = source_hash(source)
    head_digest = source_hash(Path(head)) if head else None
    if bundle:
        manifest = verify_bundle(bundle)
        if manifest["family"] != family or manifest["source_sha256"] != digest:
            raise ValueError("Source does not match the bundle")
        if manifest.get("head", {}).get("source_sha256") != head_digest:
            raise ValueError("Source head does not match the bundle")
        if manifest["input"] != {
            "kind": config.input_kind,
            "feature_names": config.feature_names,
        }:
            raise ValueError("Input configuration does not match the bundle")
        if (
            source_format == "lightgbm-text"
            and config.class_labels != manifest["classes"]
        ):
            raise ValueError("Class ordering does not match the bundle")
    if family not in SOURCE_FORMATS or source_format not in SOURCE_FORMATS[family]:
        raise ValueError("Source format does not match the selected family")
    if head and family != "sentence-transformer":
        raise ValueError(
            "A classifier head is only supported for sentence transformers"
        )
    if family == "sentence-transformer":
        from sentence_transformers import SentenceTransformer

        if not source.is_dir() or config.input_kind != "text":
            raise ValueError(
                "Sentence inference requires a local directory and text samples"
            )
        model = SentenceTransformer(
            str(source), local_files_only=True, trust_remote_code=False, device="cpu"
        )
        embeddings = model.encode(
            samples, convert_to_numpy=True, show_progress_bar=False
        )
        result = {"embeddings": embeddings}
        if head:
            import joblib

            classifier = joblib.load(head)
            result.update(
                _reference_classifier(classifier, embeddings.astype(np.float32), [])
            )
        return result
    if family == "lightgbm" and config.input_kind != "float":
        raise ValueError("LightGBM requires numeric features in training order")
    if family == "lightgbm" and source_format == "lightgbm-text":
        import lightgbm as lgb

        if len(config.class_labels) < 2:
            raise ValueError(
                "Native LightGBM models require class_labels in output order"
            )
        return _reference_classifier(
            lgb.Booster(model_file=str(source)), x, config.class_labels, True
        )
    import joblib

    model = joblib.load(source)
    return _reference_classifier(model, x, [])


def export_bundle(
    source, output, family, config, samples, *, source_format=None, head=None
):
    """Export to a new directory only after runtime parity succeeds."""
    source, output = Path(source), Path(output)
    if not isinstance(config, ExportConfig):
        config = ExportConfig.model_validate(config)
    if output.exists():
        raise ValueError("Output directory already exists")
    if source.is_dir() and output.resolve().is_relative_to(source.resolve()):
        raise ValueError("Output must be outside the source directory")
    if family not in ("classical", "lightgbm", "sentence-transformer"):
        raise ValueError("Unsupported model family")
    if source_format not in SOURCE_FORMATS[family]:
        raise ValueError("Source format does not match the selected family")
    if head and family != "sentence-transformer":
        raise ValueError(
            "A classifier head is only supported for sentence transformers"
        )
    if family == "lightgbm" and config.input_kind != "float":
        raise ValueError("LightGBM requires numeric features in training order")
    if family == "sentence-transformer" and config.input_kind != "text":
        raise ValueError("Sentence transformers require text input")
    _inputs(samples, config.input_kind, config.feature_names)
    source_digest = source_hash(source)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        directory = Path(tmp) / "bundle"
        directory.mkdir()
        manifest = {
            "schema_version": 1,
            "family": family,
            "model_id": config.model_id,
            "model_version": config.model_version,
            "taxonomy_version": config.taxonomy_version,
            "source_sha256": source_digest,
            "input": {"kind": config.input_kind, "feature_names": config.feature_names},
            "classes": [],
            "fallback": {
                "method": "source",
                "model_id": config.model_id,
                "source_sha256": source_digest,
            },
        }
        if family == "sentence-transformer":
            tokenizer, expected_embeddings = _sentence_export(
                source, samples, directory
            )
            manifest["tokenizer"] = tokenizer
            expected = {"embeddings": expected_embeddings}
            if head:
                import joblib

                head_path = Path(head)
                head_digest = source_hash(head_path)
                classifier = joblib.load(head_path)
                if not hasattr(classifier, "classes_"):
                    raise ValueError("Unsupported classical classifier head")
                classes = _plain(classifier.classes_)
                if config.class_labels and config.class_labels != classes:
                    raise ValueError("Configured class labels differ from the head")
                manifest["classes"] = classes
                manifest["head"] = {"source_sha256": head_digest}
                _classifier_export(
                    classifier,
                    directory / "head.onnx",
                    "float",
                    expected_embeddings.shape[1],
                    "classical",
                )
                expected.update(
                    _reference_classifier(
                        classifier, expected_embeddings.astype(np.float32), classes
                    )
                )
        else:
            if family == "lightgbm" and source_format == "lightgbm-text":
                import lightgbm as lgb

                model = lgb.Booster(model_file=str(source))
                classes = config.class_labels
                if len(classes) < 2:
                    raise ValueError(
                        "Native LightGBM models require class_labels in output order"
                    )
                native = True
            else:
                import joblib

                model = joblib.load(source)
                if family == "lightgbm":
                    from lightgbm import LGBMClassifier

                    if not isinstance(model, LGBMClassifier):
                        raise ValueError("Expected a LightGBM classifier")
                if not hasattr(model, "classes_"):
                    raise ValueError("Unsupported classical classifier")
                classes = _plain(model.classes_)
                native = False
            if config.class_labels and config.class_labels != classes:
                raise ValueError("Configured class labels differ from the source model")
            if len(classes) < 2:
                raise ValueError("A classifier needs at least two classes")
            manifest["classes"] = classes
            manifest["native_lightgbm"] = native
            x = _inputs(samples, config.input_kind, config.feature_names)
            width = len(config.feature_names) if config.input_kind == "float" else 1
            normalization = _classifier_export(
                model, directory / "model.onnx", config.input_kind, width, family
            )
            if normalization:
                manifest["text_normalization"] = normalization
            expected = _reference_classifier(model, x, classes, native)
        _json(directory / "preprocessing.json", config.preprocessing)
        _json(directory / "thresholds.json", config.thresholds)
        # Runtime verification uses the same tokenizer and input construction as serving.
        _json(directory / "manifest.json", manifest)
        actual = predict_bundle(directory, samples, verify=False)
        errors = {"max_abs_error": _assert_parity(actual, expected, config)}
        if "embeddings" in expected and "probabilities" in expected:
            errors["head_max_abs_error"] = _assert_parity(
                {k: actual[k] for k in ("labels", "probabilities")},
                {k: expected[k] for k in ("labels", "probabilities")},
                config,
            )
        manifest["parity"] = {
            "samples": len(samples),
            "atol": config.atol,
            "rtol": config.rtol,
            **errors,
        }
        manifest["files"] = {
            p.relative_to(directory).as_posix(): file_hash(p)
            for p in sorted(directory.rglob("*"))
            if p.is_file() and p.name != "manifest.json"
        }
        _json(directory / "manifest.json", manifest)
        verify_bundle(directory)
        os.rename(directory, output)
    return manifest
