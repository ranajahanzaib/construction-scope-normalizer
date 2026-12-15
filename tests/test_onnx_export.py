"""End-to-end checks for portable model bundles, using only local fixtures."""

import importlib
import json
import os

import joblib
import numpy as np
import pytest
from scopeatlas.onnx_export import (
    ExportConfig,
    export_bundle,
    predict_bundle,
    predict_source,
    verify_bundle,
)


def require(*modules):
    for module in modules:
        try:
            importlib.import_module(module)
        except ImportError:
            if os.environ.get("SCOPEATLAS_REQUIRE_ONNX_TESTS"):
                raise
            pytest.skip(f"Optional dependency {module} is not installed")


@pytest.fixture
def config():
    return {
        "model_id": "permit-scope",
        "model_version": "1",
        "taxonomy_version": "1",
        "preprocessing": {"description": "raw permit description"},
        "thresholds": {"abstain": 0.7},
    }


def test_classical_baseline_and_integrity(tmp_path, config):
    require("onnx", "onnxruntime", "skl2onnx")
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    samples = [
        "Café café building permit",
        "building construction permit",
        "Electrical wiring panel",
        "electrical wiring repair",
        "unknown vocabulary",
        "",
    ]
    model = make_pipeline(
        TfidfVectorizer(ngram_range=(1, 2), strip_accents="unicode", sublinear_tf=True),
        LogisticRegression(random_state=1729),
    ).fit(samples[:4], ["building", "building", "electrical", "electrical"])
    source, bundle = tmp_path / "model.joblib", tmp_path / "bundle"
    joblib.dump(model, source)
    manifest = export_bundle(source, bundle, "classical", config, samples)
    assert manifest["parity"]["samples"] == len(samples)
    assert manifest["text_normalization"]["sublinear_tf"]
    assert verify_bundle(bundle) == manifest
    result = predict_bundle(bundle, samples)
    assert result["labels"] == model.predict(samples).tolist()
    np.testing.assert_allclose(
        result["probabilities"], model.predict_proba(samples), atol=1e-4
    )
    assert json.loads((bundle / "thresholds.json").read_text()) == config["thresholds"]
    with pytest.raises(ValueError, match="already exists"):
        export_bundle(source, bundle, "classical", config, samples)
    (bundle / "thresholds.json").write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        verify_bundle(bundle)


@pytest.mark.parametrize("native", [False, True])
def test_lightgbm(tmp_path, config, native):
    require("onnx", "onnxruntime", "onnxmltools", "lightgbm")
    from lightgbm import LGBMClassifier

    x = [[0, 0], [0, 1], [1, 0], [1, 1], [4, 4], [4, 5], [5, 4], [5, 5]]
    model = LGBMClassifier(n_estimators=5, min_child_samples=1, verbosity=-1, n_jobs=1)
    model.fit(x, [0, 0, 0, 0, 1, 1, 1, 1])
    source, bundle = tmp_path / "source", tmp_path / "bundle"
    config.update(
        input_kind="float", feature_names=["area", "height"], class_labels=[0, 1]
    )
    if native:
        model.booster_.save_model(str(source))
    else:
        joblib.dump(model, source)
    manifest = export_bundle(
        source,
        bundle,
        "lightgbm",
        config,
        x,
        source_format="lightgbm-text" if native else "joblib",
    )
    assert manifest["native_lightgbm"] is native
    result = predict_bundle(bundle, x)
    np.testing.assert_allclose(
        result["probabilities"], model.predict_proba(x), atol=1e-4
    )
    fallback = predict_source(
        source,
        "lightgbm",
        config,
        x,
        source_format="lightgbm-text" if native else "joblib",
        bundle=bundle,
    )
    np.testing.assert_allclose(
        fallback["probabilities"], model.predict_proba(x), atol=1e-4
    )


def test_numeric_classifier_and_failed_export(tmp_path, config):
    require("onnx", "onnxruntime", "skl2onnx")
    from sklearn.linear_model import LinearRegression, LogisticRegression

    x = [[0, 0], [0, 1], [4, 4], [4, 5]]
    source, bundle = tmp_path / "model", tmp_path / "bundle"
    config.update(input_kind="float", feature_names=["area", "height"])
    joblib.dump(LogisticRegression().fit(x, [0, 0, 1, 1]), source)
    export_bundle(source, bundle, "classical", config, x)
    assert predict_bundle(bundle, x)["labels"] == [0, 0, 1, 1]
    joblib.dump(LinearRegression().fit(x, [0, 0, 1, 1]), source)
    with pytest.raises(ValueError, match="Unsupported classical"):
        export_bundle(source, tmp_path / "failed", "classical", config, x)
    assert not (tmp_path / "failed").exists()
    with pytest.raises(ValueError, match="Numeric samples"):
        predict_bundle(bundle, [[float("nan"), 2]])


def test_parity_failure_does_not_publish(tmp_path, config, monkeypatch):
    require("onnx", "onnxruntime", "skl2onnx")
    import scopeatlas.onnx_export as exporter
    from sklearn.linear_model import LogisticRegression

    x = [[0], [1], [4], [5]]
    config.update(input_kind="float", feature_names=["area"])
    source, output = tmp_path / "model", tmp_path / "bundle"
    joblib.dump(LogisticRegression().fit(x, [0, 0, 1, 1]), source)
    original = exporter.predict_bundle

    def mismatched(*args, **kwargs):
        result = original(*args, **kwargs)
        result["probabilities"] += 0.2
        return result

    monkeypatch.setattr(exporter, "predict_bundle", mismatched)
    with pytest.raises(ValueError, match="probabilities differ"):
        export_bundle(source, output, "classical", config, x)
    assert not output.exists()


def test_cli_export_verify_predict(tmp_path, config, monkeypatch, capsys):
    require("onnx", "onnxruntime", "skl2onnx")
    import sys

    from scopeatlas.cli import main
    from sklearn.linear_model import LogisticRegression

    x = [[0], [1], [4], [5]]
    config.update(input_kind="float", feature_names=["area"])
    source, output = tmp_path / "model", tmp_path / "bundle"
    config_path, samples_path = tmp_path / "config.json", tmp_path / "samples.json"
    config_path.write_text(json.dumps(config))
    samples_path.write_text(json.dumps(x))
    joblib.dump(LogisticRegression().fit(x, [0, 0, 1, 1]), source)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "scopeatlas",
            "export-onnx",
            "--family",
            "classical",
            "--source",
            str(source),
            "--config",
            str(config_path),
            "--samples",
            str(samples_path),
            "--output",
            str(output),
        ],
    )
    main()
    assert json.loads(capsys.readouterr().out)["family"] == "classical"
    monkeypatch.setattr(sys, "argv", ["scopeatlas", "verify-onnx", str(output)])
    main()
    assert json.loads(capsys.readouterr().out)["schema_version"] == 1
    monkeypatch.setattr(
        sys, "argv", ["scopeatlas", "predict-onnx", str(output), str(samples_path)]
    )
    main()
    assert json.loads(capsys.readouterr().out)["labels"] == [0, 0, 1, 1]
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "scopeatlas",
            "predict-source",
            "--family",
            "classical",
            "--source",
            str(source),
            "--config",
            str(config_path),
            "--samples",
            str(samples_path),
            "--bundle",
            str(output),
        ],
    )
    main()
    assert json.loads(capsys.readouterr().out)["labels"] == [0, 0, 1, 1]
    joblib.dump(LogisticRegression().fit(x, [1, 1, 0, 0]), source)
    with pytest.raises(ValueError, match="Source does not match"):
        predict_source(source, "classical", config, x, bundle=output)


def test_configuration_and_source_validation(tmp_path, config):
    with pytest.raises(ValueError, match="Thresholds"):
        ExportConfig(**(config | {"thresholds": {"abstain": 2}}))
    with pytest.raises(ValueError, match="Numeric inputs"):
        ExportConfig(**(config | {"input_kind": "float"}))
    with pytest.raises(ValueError, match="Source format"):
        export_bundle(
            tmp_path / "missing",
            tmp_path / "bundle",
            "classical",
            config,
            ["sample"],
            source_format="lightgbm-text",
        )
    source = tmp_path / "source"
    source.mkdir()
    with pytest.raises(ValueError, match="outside the source"):
        export_bundle(
            source, source / "bundle", "sentence-transformer", config, ["sample"]
        )
    (source / "link").symlink_to(tmp_path)
    with pytest.raises(ValueError, match="symbolic links"):
        export_bundle(source, tmp_path / "bundle", "classical", config, ["sample"])


def test_sentence_encoder_and_head(tmp_path, config, monkeypatch):
    require(
        "onnx",
        "onnxruntime",
        "skl2onnx",
        "torch",
        "sentence_transformers",
        "transformers",
    )
    monkeypatch.setenv("HF_HUB_OFFLINE", "1")
    monkeypatch.setenv("TRANSFORMERS_OFFLINE", "1")
    from sentence_transformers import SentenceTransformer
    from sentence_transformers.sentence_transformer import modules
    from sklearn.linear_model import LogisticRegression
    from tokenizers import Tokenizer, models, normalizers, pre_tokenizers, processors
    from transformers import BertConfig, BertModel, PreTrainedTokenizerFast

    vocab = [
        "[PAD]",
        "[CLS]",
        "[SEP]",
        "[UNK]",
        "[MASK]",
        "building",
        "permit",
        "electrical",
        "wiring",
        "repair",
        "work",
    ]
    tokenizer = Tokenizer(
        models.WordPiece({word: i for i, word in enumerate(vocab)}, unk_token="[UNK]")
    )
    tokenizer.normalizer = normalizers.BertNormalizer(lowercase=True)
    tokenizer.pre_tokenizer = pre_tokenizers.BertPreTokenizer()
    tokenizer.post_processor = processors.TemplateProcessing(
        single="[CLS] $A [SEP]", special_tokens=[("[CLS]", 1), ("[SEP]", 2)]
    )
    fast = PreTrainedTokenizerFast(
        tokenizer_object=tokenizer,
        unk_token="[UNK]",
        pad_token="[PAD]",
        cls_token="[CLS]",
        sep_token="[SEP]",
        mask_token="[MASK]",
    )
    base = tmp_path / "bert"
    fast.save_pretrained(base)
    BertModel(
        BertConfig(
            vocab_size=len(vocab),
            hidden_size=16,
            num_hidden_layers=1,
            num_attention_heads=2,
            intermediate_size=32,
            max_position_embeddings=64,
        )
    ).save_pretrained(base)
    encoder = SentenceTransformer(
        modules=[
            modules.Transformer(
                str(base),
                max_seq_length=24,
                model_kwargs={"attn_implementation": "eager"},
            ),
            modules.Pooling(16),
        ],
        device="cpu",
    )
    source = tmp_path / "encoder"
    encoder.save_pretrained(str(source), create_model_card=False)
    samples = [" building permit ", "electrical wiring repair", "work " * 40, ""]
    embeddings = encoder.encode(samples, show_progress_bar=False)
    head = LogisticRegression().fit(embeddings, [0, 1, 0, 1])
    head_path = tmp_path / "head.joblib"
    joblib.dump(head, head_path)
    bundle = tmp_path / "bundle"
    manifest = export_bundle(
        source, bundle, "sentence-transformer", config, samples, head=head_path
    )
    assert manifest["parity"]["samples"] == len(samples)
    result = predict_bundle(bundle, samples)
    np.testing.assert_allclose(result["embeddings"], embeddings, atol=1e-4, rtol=1e-3)
    assert result["labels"] == head.predict(embeddings).tolist()
    assert (bundle / "tokenizer.json").is_file()
    fallback = predict_source(
        source, "sentence-transformer", config, samples, head=head_path, bundle=bundle
    )
    np.testing.assert_allclose(fallback["embeddings"], embeddings, atol=1e-5)
    assert fallback["labels"] == result["labels"]
