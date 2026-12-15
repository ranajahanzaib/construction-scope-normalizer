import json
import sys

import pytest
from pydantic import ValidationError
from scopeatlas.cli import main
from scopeatlas.model_registry import ModelManifest, Registry, checksum


@pytest.fixture
def registry(tmp_path):
    return Registry(tmp_path / "registry.sqlite3")


def manifest(tmp_path, name="first", method="city_held_out", **overrides):
    artifact = tmp_path / f"{name}.bin"
    artifact.write_bytes(f"artifact {name}".encode())
    data = {
        "model_id": name,
        "model_family": "baseline",
        "model_version": name,
        "artifact_checksum": checksum(artifact),
        "training_dataset_version": "snapshot-1",
        "split_manifest": {
            "method": method,
            "source_fingerprint": "a" * 64,
            "seed": 1729,
        },
        "taxonomy_version": "1.0.0",
        "hyperparameters": {"weight": "balanced"},
        "evaluation_results": [
            {
                "split_type": method,
                "metric": "macro_f1",
                "value": 0.7,
                "n": 10,
                "held_out_municipality": "austin-tx"
                if method == "city_held_out"
                else None,
            }
        ],
        "calibration_configuration": {"method": "none"},
    }
    data.update(overrides)
    return ModelManifest.model_validate(data), artifact


def test_registration_lineage_and_comparison(registry, tmp_path):
    first, artifact = manifest(tmp_path)
    saved = registry.register(first, artifact)
    assert saved["promotion_status"] == "candidate"
    assert registry.active() is None
    assert registry.verify("first")["verified"]
    second, artifact2 = manifest(tmp_path, "second", parent_model_id="first")
    registry.register(second, artifact2)
    assert len(registry.list_models()) == 2
    comparison = registry.compare("first", "second")
    assert comparison["comparable"]
    assert comparison["metrics"][0]["delta_right_minus_left"] == 0
    third, artifact3 = manifest(tmp_path, "third", training_dataset_version="different")
    registry.register(third, artifact3)
    assert not registry.compare("first", "third")["comparable"]
    assert (
        registry.compare("first", "third")["metrics"][0]["delta_right_minus_left"]
        is None
    )
    with pytest.raises(ValueError, match="already registered"):
        registry.register(first, artifact)
    missing, artifact4 = manifest(tmp_path, "missing", parent_model_id="absent")
    with pytest.raises(ValueError, match="Unknown model"):
        registry.register(missing, artifact4)


def test_promotion_rollback_and_history(registry, tmp_path):
    for name in ("first", "second", "third"):
        registry.register(*manifest(tmp_path, name))
    registry.promote("first", "reviewer", "City evaluation reviewed")
    registry.promote("second", "reviewer", "Comparison reviewed")
    assert registry.get("first")["promotion_status"] == "retired"
    with pytest.raises(ValueError, match="previously active"):
        registry.rollback("third", "reviewer", "Test")
    registry.rollback("first", "reviewer", "Regression found")
    assert registry.active()["manifest"]["model_id"] == "first"
    assert registry.get("second")["promotion_status"] == "rolled_back"
    assert [(e["action"], e["previous_model_id"]) for e in registry.history()] == [
        ("promote", None),
        ("promote", "first"),
        ("rollback", "second"),
    ]
    with pytest.raises(ValueError, match="Only candidates"):
        registry.promote("first", "reviewer", "Again")
    with pytest.raises(ValueError, match="Actor and reason"):
        registry.rollback("second", "", "reason")


def test_random_split_cannot_be_promoted_even_with_city_metric(registry, tmp_path):
    model, artifact = manifest(tmp_path, method="random")
    data = model.model_dump()
    data["evaluation_results"][0].update(
        split_type="city_held_out", held_out_municipality="austin-tx"
    )
    registry.register(ModelManifest.model_validate(data), artifact)
    with pytest.raises(ValueError, match="city-held-out"):
        registry.promote("first", "reviewer", "Review")
    assert registry.active() is None
    assert registry.history() == []


def test_integrity_checked_on_register_activation_and_selection(registry, tmp_path):
    model, artifact = manifest(tmp_path)
    artifact.write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        registry.register(model, artifact)
    model, artifact = manifest(tmp_path)
    registry.register(model, artifact)
    artifact.write_bytes(b"changed")
    with pytest.raises(ValueError, match="checksum"):
        registry.promote("first", "reviewer", "Review")
    with pytest.raises(ValueError, match="checksum"):
        registry.verify("first")
    model, artifact = manifest(tmp_path)
    registry.promote("first", "reviewer", "Review")
    artifact.unlink()
    with pytest.raises(ValueError, match="checksum"):
        registry.active()


def test_invalid_manifest_and_failed_transition_do_not_change_active(
    registry, tmp_path
):
    model, artifact = manifest(tmp_path)
    data = model.model_dump()
    data["evaluation_results"][0]["held_out_municipality"] = None
    with pytest.raises(ValidationError, match="municipality"):
        ModelManifest.model_validate(data)
    data = model.model_dump()
    data["evaluation_results"] *= 2
    with pytest.raises(ValidationError, match="duplicate"):
        ModelManifest.model_validate(data)
    data = model.model_dump()
    data["artifact_checksum"] = "invalid"
    with pytest.raises(ValidationError):
        ModelManifest.model_validate(data)
    registry.register(model, artifact)
    registry.promote("first", "reviewer", "Review")
    random, path = manifest(tmp_path, "random", method="random")
    registry.register(random, path)
    with pytest.raises(ValueError):
        registry.promote("random", "reviewer", "Review")
    assert registry.active()["manifest"]["model_id"] == "first"
    assert len(registry.history()) == 1


def test_cli_round_trip_and_errors(tmp_path, monkeypatch, capsys):
    model, artifact = manifest(tmp_path)
    path = tmp_path / "manifest.json"
    path.write_text(model.model_dump_json())
    base = ["scopeatlas", "registry", "--path", str(tmp_path / "registry.sqlite3")]

    def invoke(*args):
        monkeypatch.setattr(sys, "argv", [*base, *args])
        main()
        return json.loads(capsys.readouterr().out)

    assert (
        invoke("register", str(path), "--artifact", str(artifact))["promotion_status"]
        == "candidate"
    )
    assert invoke("show", "first")["manifest"]["model_id"] == "first"
    assert invoke("verify", "first")["verified"]
    assert (
        invoke("promote", "first", "--actor", "reviewer", "--reason", "Review")[
            "promotion_status"
        ]
        == "active"
    )
    assert invoke("active")["manifest"]["model_id"] == "first"
    assert len(invoke("history")) == 1
    with pytest.raises(SystemExit, match="Unknown model"):
        invoke("show", "unknown")


def test_promotion_needs_city_results_and_rollback_checks_integrity(registry, tmp_path):
    first, artifact = manifest(tmp_path)
    registry.register(first, artifact)
    registry.promote("first", "reviewer", "Reviewed")
    second, second_artifact = manifest(tmp_path, "second", evaluation_results=[])
    registry.register(second, second_artifact)
    with pytest.raises(ValueError, match="city-held-out"):
        registry.promote("second", "reviewer", "Reviewed")
    third, third_artifact = manifest(tmp_path, "third")
    registry.register(third, third_artifact)
    registry.promote("third", "reviewer", "Reviewed")
    artifact.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        registry.rollback("first", "reviewer", "Regression")
    assert registry.active()["manifest"]["model_id"] == "third"
    assert len(registry.history()) == 2


def test_comparison_omits_deltas_for_different_support(registry, tmp_path):
    first, artifact = manifest(tmp_path)
    registry.register(first, artifact)
    results = first.model_dump()["evaluation_results"]
    results[0]["n"] = 12
    second, artifact2 = manifest(tmp_path, "second", evaluation_results=results)
    registry.register(second, artifact2)
    comparison = registry.compare("first", "second")
    assert comparison["comparable"]
    assert comparison["metrics"][0]["delta_right_minus_left"] is None
