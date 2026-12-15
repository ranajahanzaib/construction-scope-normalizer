import json

import pytest
from fastapi.testclient import TestClient
from scopeatlas import review_workflow as workflow
from scopeatlas.api import app

ADMIN = "a" * 40


@pytest.fixture
def review_env(tmp_path, monkeypatch):
    source = tmp_path / "permits.jsonl"
    source.write_text(
        "".join(
            json.dumps(
                {
                    "record_id": f"r{i}",
                    "municipality_id": "city-a" if i < 3 else "city-b",
                    "processed_description": f"replace roof section {i}",
                    "source_permit_type": "private label",
                }
            )
            + "\n"
            for i in range(1, 5)
        )
    )
    monkeypatch.setenv("SCOPEATLAS_DATA", str(source))
    monkeypatch.setenv("SCOPEATLAS_REVIEWS_DB", str(tmp_path / "reviews.sqlite3"))
    monkeypatch.setenv("SCOPEATLAS_REVIEW_ADMIN_TOKEN", ADMIN)
    tokens = {
        name: workflow.issue_credential(name) for name in ("a", "b", "judge", "other")
    }
    return TestClient(app), tokens, tmp_path


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def create(client, rid, **signals):
    return client.post(
        "/api/v1/review-tasks",
        headers=headers(ADMIN),
        json={
            "record_id": rid,
            "reviewers": ["a", "b"],
            "adjudicator": "judge",
            **signals,
        },
    )


def annotation(rid, reviewer, scope="envelope.roofing", **extra):
    return {"record_id": rid, "reviewer_id": reviewer, "primary_scope": scope, **extra}


def submit(client, tokens, rid, reviewer, **extra):
    return client.post(
        f"/api/v1/review-tasks/{rid}/submissions",
        headers=headers(tokens[reviewer]),
        json=annotation(rid, reviewer, **extra),
    )


def test_assignments_blind_access_and_independence(review_env):
    client, tokens, _ = review_env
    assert (
        client.post(
            "/api/v1/review-tasks",
            json={"record_id": "r1", "reviewers": ["a", "b"], "adjudicator": "judge"},
        ).status_code
        == 401
    )
    assert (
        create(
            client,
            "r1",
            confidence=0.1,
            novelty=0.9,
            disagreement=0.8,
            conflict=True,
            category="envelope.roofing",
        ).status_code
        == 200
    )
    assert create(client, "r1").status_code == 409
    assert (
        client.get(
            "/api/v1/review-tasks/r1?reviewer_id=judge", headers=headers(tokens["a"])
        ).status_code
        == 403
    )
    view = client.get(
        "/api/v1/review-tasks/r1?reviewer_id=a", headers=headers(tokens["a"])
    ).json()
    assert set(view) == {
        "record_id",
        "description",
        "taxonomy_version",
        "role",
        "submitted",
    }
    assert "private label" not in str(view)
    assert all(
        p["record_id"] != "r1" for p in client.get("/api/v1/permits").json()["items"]
    )
    assert (
        client.get(
            "/api/v1/review-tasks/r1/adjudication?reviewer_id=judge",
            headers=headers(tokens["judge"]),
        ).status_code
        == 409
    )
    assert (
        submit(client, tokens, "r1", "a", annotation_status="draft").status_code == 422
    )
    assert submit(client, tokens, "r1", "a").json()["status"] == "awaiting_reviews"
    assert submit(client, tokens, "r1", "a").status_code == 409
    assert (
        client.get(
            "/api/v1/review-tasks/r1/adjudication?reviewer_id=a",
            headers=headers(tokens["a"]),
        ).status_code
        == 403
    )
    assert (
        client.post("/api/v1/reviews", json=annotation("r1", "other")).status_code
        == 409
    )
    assert client.get("/api/v1/permits/r1/reviews").json()["items"] == []
    assert (
        submit(client, tokens, "r1", "b", scope="energy.solar").json()["status"]
        == "needs_adjudication"
    )
    adjudication = client.get(
        "/api/v1/review-tasks/r1/adjudication?reviewer_id=judge",
        headers=headers(tokens["judge"]),
    ).json()
    assert len(adjudication["submissions"]) == 2
    assert adjudication["agreement"]["primary_agreement"] == 0
    assert (
        client.get("/api/v1/review-agreement", headers=headers(ADMIN)).json()[
            "overall"
        ]["n"]
        == 1
    )
    assert client.get("/api/v1/review-exports").status_code in (404, 405)


def test_adjudication_gold_and_immutable_versioned_exports(review_env):
    client, tokens, _ = review_env
    for rid in ("r1", "r2", "r3"):
        assert create(client, rid).status_code == 200
        assert submit(client, tokens, rid, "a").status_code == 200
        assert submit(client, tokens, rid, "b", scope="energy.solar").status_code == 200
        body = annotation(rid, "judge", reason="Reviewed source evidence")
        response = client.post(
            f"/api/v1/review-tasks/{rid}/adjudication",
            headers=headers(tokens["judge"]),
            json=body,
        )
        assert response.json()["status"] == "adjudicated"
        assert (
            client.post(
                f"/api/v1/review-tasks/{rid}/adjudication",
                headers=headers(tokens["judge"]),
                json=body,
            ).status_code
            == 409
        )
    assert (
        client.post(
            "/api/v1/review-tasks/r1/lock-gold",
            headers=headers(tokens["judge"]),
            json={"reviewer_id": "judge"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/review-tasks/r1/lock-gold",
            headers=headers(tokens["a"]),
            json={"reviewer_id": "a"},
        ).status_code
        == 403
    )

    def export(version, gold=False):
        return client.post(
            "/api/v1/review-exports",
            headers=headers(ADMIN),
            json={"version": version, "gold": gold},
        ).json()

    gold = export("v1", True)
    assert [x["record_id"] for x in gold["items"]] == ["r1"]
    training = export("v1")
    assert [x["record_id"] for x in training["items"]] == ["r2", "r3"]
    assert (
        training["items"][0]["review_provenance"]["reason"]
        == "Reviewed source evidence"
    )
    assert (
        client.post(
            "/api/v1/review-tasks/r2/lock-gold",
            headers=headers(tokens["judge"]),
            json={"reviewer_id": "judge"},
        ).status_code
        == 409
    )
    assert create(client, "r4").status_code == 200
    submit(client, tokens, "r4", "a")
    submit(client, tokens, "r4", "b")
    assert export("v1") == training
    assert len(export("v2")["items"]) == 3
    assert export("../bad").get("detail") == "Invalid dataset version"


def test_priority_queue_and_credential_rotation(review_env):
    client, tokens, _ = review_env
    assert (
        create(client, "r1", confidence=0.95, category="envelope.roofing").status_code
        == 200
    )
    assert (
        create(
            client,
            "r2",
            confidence=0.1,
            novelty=0.9,
            disagreement=0.8,
            conflict=True,
            category="energy.solar",
        ).status_code
        == 200
    )
    assert (
        create(client, "r3", confidence=0.9, category="envelope.roofing").status_code
        == 200
    )
    queue = client.get("/api/v1/review-queue", headers=headers(ADMIN)).json()
    assert queue[0]["record_id"] == "r2"
    assert queue[0]["priority_factors"]["rare_category"] == 1
    pending = client.get(
        "/api/v1/review-tasks?reviewer_id=a", headers=headers(tokens["a"])
    ).json()
    assert pending["items"][0]["record_id"] == "r2"
    submit(client, tokens, "r2", "a")
    assert (
        len(
            client.get(
                "/api/v1/review-tasks?reviewer_id=a", headers=headers(tokens["a"])
            ).json()["items"]
        )
        == 2
    )
    replacement = workflow.issue_credential("a")
    assert (
        client.get(
            "/api/v1/review-tasks?reviewer_id=a", headers=headers(tokens["a"])
        ).status_code
        == 401
    )
    assert (
        client.get(
            "/api/v1/review-tasks?reviewer_id=a", headers=headers(replacement)
        ).status_code
        == 200
    )
    workflow.revoke_credential("a")
    assert (
        client.get(
            "/api/v1/review-tasks?reviewer_id=a", headers=headers(replacement)
        ).status_code
        == 401
    )


def test_snapshot_description_and_cli_export(review_env, monkeypatch):
    import hashlib
    import sys

    from scopeatlas.cli import main

    client, tokens, tmp = review_env
    assert create(client, "r1").status_code == 200
    source = tmp / "permits.jsonl"
    source.write_text(
        source.read_text().replace("replace roof section 1", "changed source")
    )
    view = client.get(
        "/api/v1/review-tasks/r1?reviewer_id=a", headers=headers(tokens["a"])
    ).json()
    assert view["description"] == "replace roof section 1"
    submit(client, tokens, "r1", "a")
    assert submit(client, tokens, "r1", "b").json()["status"] == "agreed"
    assert (
        client.post(
            "/api/v1/review-tasks/r1/lock-gold",
            headers=headers(tokens["judge"]),
            json={"reviewer_id": "judge"},
        ).status_code
        == 200
    )
    out = tmp / "gold.jsonl"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "scopeatlas",
            "export-reviewed",
            "--version",
            "v1",
            "--gold",
            "--output",
            str(out),
        ],
    )
    main()
    assert json.loads(out.read_text())["description"] == "replace roof section 1"
    manifest = json.loads(out.with_suffix(".manifest.json").read_text())
    assert manifest["record_count"] == 1
    assert manifest["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    main()


def test_legacy_records_are_quarantined_when_managed(review_env):
    client, tokens, _ = review_env
    assert (
        client.post("/api/v1/reviews", json=annotation("r1", "old")).status_code == 200
    )
    assert create(client, "r1").status_code == 200
    assert client.get("/api/v1/reviews/export").json()["items"] == []
    assert client.get("/api/v1/permits/r1/reviews").json()["items"] == []
    assert submit(client, tokens, "r1", "a").status_code == 200
    assert submit(client, tokens, "r1", "b").status_code == 200


def test_invalid_assignments_and_unconfigured_admin(review_env, monkeypatch):
    client, _, _ = review_env
    response = client.post(
        "/api/v1/review-tasks",
        headers=headers(ADMIN),
        json={
            "record_id": "r1",
            "reviewers": ["a", "a"],
            "adjudicator": "judge",
        },
    )
    assert response.status_code == 422
    response = client.post(
        "/api/v1/review-tasks",
        headers=headers(ADMIN),
        json={
            "record_id": "r1",
            "reviewers": ["a", "missing"],
            "adjudicator": "judge",
        },
    )
    assert response.status_code == 422
    monkeypatch.delenv("SCOPEATLAS_REVIEW_ADMIN_TOKEN")
    assert client.get("/api/v1/review-queue", headers=headers(ADMIN)).status_code == 503


def test_reassignment_preserves_submitted_reviews(review_env):
    client, tokens, _ = review_env
    assert create(client, "r1").status_code == 200
    assert submit(client, tokens, "r1", "a").status_code == 200
    path = "/api/v1/review-tasks/r1/reassign"
    body = {"previous_reviewer": "a", "new_reviewer": "other", "reason": "Unavailable"}
    assert client.post(path, headers=headers(ADMIN), json=body).status_code == 409
    body["previous_reviewer"] = "b"
    assert client.post(path, headers=headers(ADMIN), json=body).status_code == 200
    assert submit(client, tokens, "r1", "b").status_code == 403
    assert (
        client.post(
            path,
            headers=headers(ADMIN),
            json={
                "previous_reviewer": "other",
                "new_reviewer": "b",
                "reason": "Reversal",
            },
        ).status_code
        == 409
    )
    assert submit(client, tokens, "r1", "other").json()["status"] == "agreed"
