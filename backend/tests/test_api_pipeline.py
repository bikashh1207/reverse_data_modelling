"""API tests for the credential-free pipeline: DDL -> glossary -> models -> charts."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from main import app
from services import render_service

BACKEND = Path(__file__).resolve().parent.parent
DDL = (BACKEND / "data" / "ddl" / "credit_risk.sql").read_bytes()
GLOSSARY = (BACKEND / "data" / "glossary" / "credit_risk_glossary.csv").read_bytes()

PROJECT = "automated-data-modeling"
DATASET = "reverse_data_modelling_poc"


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def ddl_session(client: TestClient) -> tuple[TestClient, dict[str, str]]:
    response = client.post(
        "/api/connect/ddl", files={"file": ("credit_risk.sql", DDL, "application/sql")}
    )
    assert response.status_code == 200, response.text
    return client, {"X-Session-Id": response.json()["session_id"]}


@pytest.fixture
def full_session(ddl_session) -> tuple[TestClient, dict[str, str]]:
    client, headers = ddl_session
    client.post(
        "/api/glossary/upload",
        headers=headers,
        files={"file": ("glossary.csv", GLOSSARY, "text/csv")},
    )
    client.post(
        "/api/pdm/generate",
        headers=headers,
        json={"project_id": PROJECT, "dataset_id": DATASET},
    )
    client.post("/api/ldm/generate", headers=headers)
    client.post("/api/cdm/generate", headers=headers)
    return client, headers


# ---------------------------------------------------------------------------
# DDL connection
# ---------------------------------------------------------------------------


def test_ddl_session_needs_no_credentials(ddl_session) -> None:
    client, headers = ddl_session
    status = client.get("/api/session", headers=headers).json()
    assert status["connected"] is True
    assert status["project_id"] == PROJECT


def test_ddl_session_lists_tables_without_a_warehouse(ddl_session) -> None:
    client, headers = ddl_session
    tables = client.get(
        "/api/tables", headers=headers, params={"project": PROJECT, "dataset": DATASET}
    ).json()
    assert len(tables) == 8
    # A DDL script describes structure, not data, so row counts are honestly absent.
    assert all(t["row_count"] is None for t in tables)


def test_ddl_upload_rejects_a_file_with_no_create_table(client: TestClient) -> None:
    response = client.post(
        "/api/connect/ddl", files={"file": ("x.sql", b"SELECT 1;", "application/sql")}
    )
    assert response.status_code == 400
    assert "CREATE TABLE" in response.json()["detail"]


def test_ddl_upload_rejects_an_empty_file(client: TestClient) -> None:
    assert (
        client.post("/api/connect/ddl", files={"file": ("x.sql", b"", "application/sql")}).status_code
        == 400
    )


# ---------------------------------------------------------------------------
# Glossary
# ---------------------------------------------------------------------------


def test_glossary_upload_and_rollup(ddl_session) -> None:
    client, headers = ddl_session
    response = client.post(
        "/api/glossary/upload",
        headers=headers,
        files={"file": ("glossary.csv", GLOSSARY, "text/csv")},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["shape"] == "column"
    assert body["terms_stored"] == 8
    assert body["columns_stored"] == 197
    assert body["warnings"] == []


def test_glossary_search_and_domain_filter(full_session) -> None:
    client, headers = full_session

    risk = client.get("/api/glossary", headers=headers, params={"domain": "Risk Measurement"}).json()
    assert {t["term"] for t in risk["terms"]} == {"Risk Assessment", "Risk Metric Snapshot"}

    ecl = client.get("/api/glossary", headers=headers, params={"search": "expected credit loss"}).json()
    assert ecl["columns"], "expected at least one ECL column to match"


def test_glossary_exposes_open_questions(full_session) -> None:
    client, headers = full_session
    view = client.get("/api/glossary", headers=headers).json()
    flagged = {(q["table_name"], q["physical_column"]) for q in view["open_questions"]}
    assert ("collateral", "release_date") in flagged
    assert ("customer", "group_parent_id") in flagged


def test_manual_glossary_entry(ddl_session) -> None:
    client, headers = ddl_session
    response = client.post(
        "/api/glossary/manual",
        headers=headers,
        json={
            "terms": [
                {
                    "term": "Watchlist",
                    "definition": "Heightened monitoring status.",
                    "synonyms": ["Early Warning"],
                    "domain": "Credit Events",
                }
            ],
            "replace": True,
        },
    )
    assert response.status_code == 200
    assert response.json()["terms_stored"] == 1

    assert client.delete("/api/glossary/Watchlist", headers=headers).status_code == 204
    assert client.delete("/api/glossary/Watchlist", headers=headers).status_code == 404


# ---------------------------------------------------------------------------
# Model generation ordering
# ---------------------------------------------------------------------------


def test_ldm_requires_a_pdm_first(ddl_session) -> None:
    client, headers = ddl_session
    response = client.post("/api/ldm/generate", headers=headers)
    assert response.status_code == 404
    assert "pdm/generate" in response.json()["detail"]


def test_cdm_requires_an_ldm_first(ddl_session) -> None:
    client, headers = ddl_session
    client.post(
        "/api/pdm/generate", headers=headers, json={"project_id": PROJECT, "dataset_id": DATASET}
    )
    response = client.post("/api/cdm/generate", headers=headers)
    assert response.status_code == 404
    assert "ldm/generate" in response.json()["detail"]


def test_requesting_claude_without_a_key_is_an_explicit_error(full_session) -> None:
    """Silently using the rules engine when Claude was asked for would mislead."""
    client, headers = full_session
    response = client.post("/api/ldm/generate", headers=headers, params={"use_claude": True})
    assert response.status_code == 400
    assert "ANTHROPIC_API_KEY" in response.json()["detail"]


def test_full_pipeline_shapes(full_session) -> None:
    client, headers = full_session
    pdm = client.get("/api/pdm", headers=headers).json()
    ldm = client.get("/api/ldm", headers=headers).json()
    cdm = client.get("/api/cdm", headers=headers).json()

    assert len(pdm["entities"]) == 8 and len(pdm["relationships"]) == 13
    assert len(ldm["entities"]) == 8
    assert len(cdm["concepts"]) == 6

    status = client.get("/api/session", headers=headers).json()
    assert status["has_pdm"] and status["has_ldm"] and status["has_cdm"]


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("model", ["pdm", "ldm", "cdm"])
def test_svg_chart_endpoint(full_session, model: str) -> None:
    client, headers = full_session
    response = client.get(f"/api/charts/{model}", headers=headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert response.text.startswith("<svg")


@pytest.mark.parametrize("model", ["pdm", "ldm", "cdm"])
def test_mermaid_chart_endpoint(full_session, model: str) -> None:
    client, headers = full_session
    response = client.get(f"/api/charts/{model}", headers=headers, params={"format": "mermaid"})
    assert response.status_code == 200
    assert response.text.startswith("erDiagram")


def test_chart_for_an_ungenerated_model_is_404(ddl_session) -> None:
    client, headers = ddl_session
    assert client.get("/api/charts/pdm", headers=headers).status_code == 404


def test_unknown_model_name_is_404(full_session) -> None:
    client, headers = full_session
    response = client.get("/api/charts/nonsense", headers=headers)
    assert response.status_code == 404
    assert "pdm" in response.json()["detail"]


@pytest.mark.skipif(not render_service.is_available(), reason="no headless browser available")
def test_png_export_produces_a_real_image(full_session) -> None:
    client, headers = full_session
    response = client.get("/api/charts/pdm", headers=headers, params={"format": "png", "scale": 1})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    # PNG magic number, then a non-trivial payload.
    assert response.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(response.content) > 20_000


@pytest.mark.skipif(not render_service.is_available(), reason="no headless browser available")
def test_pdf_export_produces_a_real_document(full_session) -> None:
    client, headers = full_session
    response = client.get("/api/charts/cdm", headers=headers, params={"format": "pdf"})
    assert response.status_code == 200
    assert response.content[:5] == b"%PDF-"


def test_download_flag_sets_a_filename(full_session) -> None:
    client, headers = full_session
    response = client.get(
        "/api/charts/pdm", headers=headers, params={"format": "svg", "download": True}
    )
    assert 'filename="pdm.svg"' in response.headers["content-disposition"]
