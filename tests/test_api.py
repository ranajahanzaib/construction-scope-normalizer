from fastapi.testclient import TestClient
from scopeatlas.api import app

client = TestClient(app)


def test_health_and_taxonomy_routes():
    assert client.get("/health").json()["status"] == "ok"
    response = client.get("/api/v1/taxonomy")
    assert response.status_code == 200
    assert response.json()["taxonomy_version"] == "1.1.0"


def test_classification_route_returns_evidence_and_discloses_weak_label():
    response = client.post(
        "/api/v1/classify", json={"description": "Replace existing roof covering"}
    )
    assert response.status_code == 200
    result = response.json()
    assert result["primary_scope"]["scope_id"] == "envelope.roofing"
    assert result["review_status"] == "unreviewed_heuristic"
    assert result["evidence_terms"]
    assert any(
        e["type"] == "building_component" and e["text"] == "roof covering"
        for e in result["extracted_entities"]
    )


def test_classification_route_rejects_empty_or_oversized_text():
    assert client.post("/api/v1/classify", json={"description": ""}).status_code == 422
    assert (
        client.post("/api/v1/classify", json={"description": "x" * 12001}).status_code
        == 422
    )
