from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

# Ensure settings parse during module imports in test runtime.
os.environ.setdefault("DEBUG", "false")

from backend.api.routes import trajectory2_routes


@pytest.fixture
def phase1_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    app = FastAPI()
    app.include_router(trajectory2_routes.router, prefix="/api/trajectory2")

    async def fake_current_user() -> SimpleNamespace:
        return SimpleNamespace(id="test-user", email="qa@example.com")

    async def fake_db():
        yield None

    app.dependency_overrides[trajectory2_routes.get_current_user] = fake_current_user
    app.dependency_overrides[trajectory2_routes.get_db_session] = fake_db

    monkeypatch.setattr(trajectory2_routes, "RUNS_ROOT", tmp_path / "runs")

    async def fake_recommend(*, db, query: str):
        base = [
            {
                "opportunity_id": "notice-001",
                "title": "Cloud Incident Response Platform",
                "agency": "DHS",
                "source_url": "https://example.gov/notice-001",
                "relevance_score": 0.94,
                "confidence_score": 0.91,
                "semantic_score": 0.9,
                "token_overlap": 0.88,
                "domain_match": 0.87,
                "software_relevance_score": 0.95,
                "software_is_relevant": True,
                "software_positive_hits": ["platform", "cloud", "api"],
                "software_negative_hits": [],
                "relevance_reason": "semantic=0.900; token=0.880; domain=0.870; software=0.950",
            },
            {
                "opportunity_id": "notice-002",
                "title": "Case Management SaaS Modernization",
                "agency": "VA",
                "source_url": "https://example.gov/notice-002",
                "relevance_score": 0.89,
                "confidence_score": 0.87,
                "semantic_score": 0.86,
                "token_overlap": 0.84,
                "domain_match": 0.83,
                "software_relevance_score": 0.93,
                "software_is_relevant": True,
                "software_positive_hits": ["saas", "application", "integration"],
                "software_negative_hits": [],
                "relevance_reason": "semantic=0.860; token=0.840; domain=0.830; software=0.930",
            },
            {
                "opportunity_id": "notice-003",
                "title": "Analytics Dashboard Enhancement",
                "agency": "GSA",
                "source_url": "https://example.gov/notice-003",
                "relevance_score": 0.78,
                "confidence_score": 0.74,
                "semantic_score": 0.75,
                "token_overlap": 0.73,
                "domain_match": 0.72,
                "software_relevance_score": 0.79,
                "software_is_relevant": True,
                "software_positive_hits": ["analytics", "dashboard"],
                "software_negative_hits": [],
                "relevance_reason": "semantic=0.750; token=0.730; domain=0.720; software=0.790",
            },
        ]
        top2 = base[:2]
        return base, top2, 2

    def fake_run_pipeline(notice_id: str):
        run_dir = trajectory2_routes.RUNS_ROOT / notice_id
        (run_dir / "agent_outputs").mkdir(parents=True, exist_ok=True)
        (run_dir / "final_solution").mkdir(parents=True, exist_ok=True)
        (run_dir / "validation").mkdir(parents=True, exist_ok=True)

        for rel in [
            "agent_outputs/agent1_requirements.json",
            "agent_outputs/agent2_architecture.json",
            "agent_outputs/agent3_solution.json",
            "final_solution/final_package.json",
            "validation/traceability_matrix.json",
        ]:
            target = run_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("{}", encoding="utf-8")

        return run_dir, False

    monkeypatch.setattr(trajectory2_routes, "_recommend_software_opportunities", fake_recommend)
    monkeypatch.setattr(trajectory2_routes, "_run_pipeline_for_notice", fake_run_pipeline)
    monkeypatch.setattr(trajectory2_routes, "_ensure_extended_artifacts", lambda **kwargs: [])

    return app


@pytest.fixture
def phase1_client(phase1_app: FastAPI) -> TestClient:
    return TestClient(phase1_app)


def test_software_scoring_prefers_software_over_hardware() -> None:
    software_item = {
        "title": "Enterprise API platform and cloud integration",
        "description": "Build software platform with security automation and analytics",
        "agency": "DHS",
    }
    hardware_item = {
        "title": "Road paving and asphalt resurfacing services",
        "description": "construction heavy equipment and concrete replacement",
        "agency": "DOT",
    }

    software_score, _, _, software_ok = trajectory2_routes._software_signal_score(software_item)
    hardware_score, _, _, hardware_ok = trajectory2_routes._software_signal_score(hardware_item)

    assert software_ok is True
    assert software_score > hardware_score
    assert hardware_ok is False


def test_recommend_endpoint_returns_selection_contract(phase1_client: TestClient) -> None:
    response = phase1_client.post("/api/trajectory2/recommend", json={"query": "federal cybersecurity software"})
    assert response.status_code == 200

    payload = response.json()
    assert payload["selection_required"] is True
    assert len(payload["top_10"]) == 3
    assert len(payload["top_2_recommended"]) == 2
    assert payload["top_2_recommended"][0]["opportunity_id"] == "notice-001"


def test_execute_rejects_selection_outside_top2(phase1_client: TestClient) -> None:
    response = phase1_client.post(
        "/api/trajectory2/execute",
        json={
            "query": "federal cybersecurity software",
            "selected_notice_id": "notice-003",
            "top_10_notice_ids": ["notice-001", "notice-002", "notice-003"],
            "top_2_notice_ids": ["notice-001", "notice-002"],
        },
    )
    assert response.status_code == 422
    assert "selected_notice_id" in response.json()["detail"]


def test_execute_writes_selection_audit(phase1_client: TestClient) -> None:
    response = phase1_client.post(
        "/api/trajectory2/execute",
        json={
            "query": "federal cybersecurity software",
            "selected_notice_id": "notice-001",
            "top_10_notice_ids": ["notice-001", "notice-002", "notice-003"],
            "top_2_notice_ids": ["notice-001", "notice-002"],
        },
    )
    assert response.status_code == 200

    payload = response.json()
    assert payload["selected_notice_id"] == "notice-001"
    assert payload["selection_required"] is True
    assert payload["selection_audit"]["selected_notice_id"] == "notice-001"

    audit_path = trajectory2_routes.RUNS_ROOT / "notice-001" / "validation" / "selection_audit.json"
    assert audit_path.exists()
    audit_payload = json.loads(audit_path.read_text(encoding="utf-8"))
    assert audit_payload["selected_notice_id"] == "notice-001"
    assert audit_payload["selection_reason"] == "user_selected_from_top_2_recommendations"


def test_notice_id_validation_blocks_path_traversal() -> None:
    with pytest.raises(Exception):
        trajectory2_routes._normalize_notice_id("../../etc/passwd")
