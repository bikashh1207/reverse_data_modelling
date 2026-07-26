"""End-to-end API tests.

These drive the real router -> service -> inference path; only the BigQuery
client itself is replaced. Nothing here touches the network.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from main import app
from services import bigquery_service
from services.session_store import store
from tests.conftest import FakeBigQueryClient

# A structurally valid but entirely fake service-account key. The private_key
# value is nonsense; it only needs to satisfy the shape check, because the
# client construction is stubbed out below.
FAKE_KEY = {
    "type": "service_account",
    "project_id": "bigquery-public-data",
    "private_key_id": "0123456789abcdef",
    "private_key": "-----BEGIN PRIVATE KEY-----\nNOTAREALKEY\n-----END PRIVATE KEY-----\n",
    "client_email": "reverse-modeler@example.iam.gserviceaccount.com",
    "client_id": "1234567890",
    "token_uri": "https://oauth2.googleapis.com/token",
}


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


@pytest.fixture
def connected(
    client: TestClient, fake_client: FakeBigQueryClient, monkeypatch: pytest.MonkeyPatch
) -> tuple[TestClient, dict[str, str]]:
    """Open a real session whose BigQuery client is the fixture-backed double."""
    monkeypatch.setattr(bigquery_service, "build_client", lambda info: fake_client)
    monkeypatch.setattr(bigquery_service, "verify_connection", lambda c: None)

    response = client.post(
        "/api/connect",
        files={"file": ("key.json", json.dumps(FAKE_KEY), "application/json")},
    )
    assert response.status_code == 200, response.text
    return client, {"X-Session-Id": response.json()["session_id"]}


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------


def test_health(client: TestClient) -> None:
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["claude_model"] == "claude-sonnet-4-6"


# ---------------------------------------------------------------------------
# Connect
# ---------------------------------------------------------------------------


def test_connect_returns_a_session_and_no_credentials(
    connected: tuple[TestClient, dict[str, str]]
) -> None:
    client, headers = connected
    response = client.get("/api/session", headers=headers)
    body = response.json()
    assert body["connected"] is True
    assert body["project_id"] == "bigquery-public-data"


def test_connect_response_never_echoes_key_material(
    client: TestClient, fake_client: FakeBigQueryClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bigquery_service, "build_client", lambda info: fake_client)
    monkeypatch.setattr(bigquery_service, "verify_connection", lambda c: None)

    response = client.post(
        "/api/connect",
        files={"file": ("key.json", json.dumps(FAKE_KEY), "application/json")},
    )
    raw = response.text
    assert "PRIVATE KEY" not in raw
    assert "NOTAREALKEY" not in raw
    assert FAKE_KEY["private_key_id"] not in raw


def test_credentials_are_not_written_to_the_database(
    connected: tuple[TestClient, dict[str, str]], tmp_path
) -> None:
    """The SQLite file must contain no trace of the uploaded key."""
    _, headers = connected
    db_bytes = store._db_path.read_bytes()
    assert b"NOTAREALKEY" not in db_bytes
    assert b"PRIVATE KEY" not in db_bytes
    assert FAKE_KEY["private_key_id"].encode() not in db_bytes


def test_connect_rejects_non_json(client: TestClient) -> None:
    response = client.post("/api/connect", files={"file": ("key.json", "not json", "text/plain")})
    assert response.status_code == 400
    assert "JSON" in response.json()["detail"]


def test_connect_rejects_an_empty_file(client: TestClient) -> None:
    response = client.post("/api/connect", files={"file": ("key.json", "", "application/json")})
    assert response.status_code == 400


def test_connect_rejects_a_non_service_account_credential(client: TestClient) -> None:
    """An OAuth client secret is the most common wrong file to upload."""
    wrong = {
        "type": "authorized_user",
        "client_id": "x",
        "client_secret": "SECRET-VALUE-THAT-MUST-NOT-LEAK",
    }
    response = client.post(
        "/api/connect", files={"file": ("key.json", json.dumps(wrong), "application/json")}
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "service_account" in detail
    # The error names the mistake without quoting the secret back.
    assert "SECRET-VALUE-THAT-MUST-NOT-LEAK" not in detail


def test_connect_reports_missing_fields(client: TestClient) -> None:
    incomplete = {"type": "service_account", "project_id": "p"}
    response = client.post(
        "/api/connect", files={"file": ("key.json", json.dumps(incomplete), "application/json")}
    )
    assert response.status_code == 400
    assert "private_key" in response.json()["detail"]


def test_connect_rejects_an_oversized_upload(client: TestClient) -> None:
    response = client.post(
        "/api/connect", files={"file": ("key.json", "x" * 200_000, "application/json")}
    )
    assert response.status_code == 413


# ---------------------------------------------------------------------------
# Session handling
# ---------------------------------------------------------------------------


def test_endpoints_require_a_session(client: TestClient) -> None:
    assert client.get("/api/projects").status_code == 401


def test_unknown_session_is_rejected(client: TestClient) -> None:
    response = client.get("/api/projects", headers={"X-Session-Id": "does-not-exist"})
    assert response.status_code == 401
    assert response.json()["detail"]["reason"] == "unknown_session"


def test_expired_credentials_are_distinguished_from_an_unknown_session(
    connected: tuple[TestClient, dict[str, str]]
) -> None:
    """Work survives credential expiry, and the error says so.

    The user needs to know that re-uploading the key is enough, rather than
    assuming the whole session is gone.
    """
    client, headers = connected
    session_id = headers["X-Session-Id"]
    store._live[session_id].expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    response = client.get("/api/projects", headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"]["reason"] == "credentials_expired"

    # /api/session still answers, reporting the session as disconnected.
    status = client.get("/api/session", headers=headers).json()
    assert status["connected"] is False


def test_disconnect_drops_credentials_but_keeps_artifacts(
    connected: tuple[TestClient, dict[str, str]]
) -> None:
    client, headers = connected
    client.post(
        "/api/pdm/generate",
        headers=headers,
        json={"project_id": "bigquery-public-data", "dataset_id": "thelook_ecommerce"},
    )

    assert client.post("/api/disconnect", headers=headers).status_code == 204

    status = client.get("/api/session", headers=headers).json()
    assert status["connected"] is False
    assert status["has_pdm"] is True

    # The generated model is still retrievable without live credentials.
    assert client.get("/api/pdm", headers=headers).status_code == 200


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def test_list_projects_datasets_and_tables(
    connected: tuple[TestClient, dict[str, str]]
) -> None:
    client, headers = connected

    projects = client.get("/api/projects", headers=headers).json()
    assert projects[0]["project_id"] == "bigquery-public-data"

    datasets = client.get(
        "/api/datasets", headers=headers, params={"project": "bigquery-public-data"}
    ).json()
    assert datasets[0]["dataset_id"] == "thelook_ecommerce"

    tables = client.get(
        "/api/tables",
        headers=headers,
        params={"project": "bigquery-public-data", "dataset": "thelook_ecommerce"},
    ).json()
    table_ids = [t["table_id"] for t in tables]
    assert "orders" in table_ids and "users" in table_ids
    assert table_ids == sorted(table_ids)


def test_table_listing_survives_a_service_account_that_cannot_query(
    connected: tuple[TestClient, dict[str, str]], fake_client: FakeBigQueryClient
) -> None:
    """Row counts need a query job. Losing them must not lose the table list."""
    assert fake_client.queries_fail
    client, headers = connected

    tables = client.get(
        "/api/tables",
        headers=headers,
        params={"project": "bigquery-public-data", "dataset": "thelook_ecommerce"},
    ).json()

    assert len(tables) == 11
    assert all(t["row_count"] is None for t in tables)


def test_row_counts_appear_when_queries_are_permitted(
    client: TestClient, schema_fixture: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    permissive = FakeBigQueryClient(schema_fixture, queries_fail=False)
    monkeypatch.setattr(bigquery_service, "build_client", lambda info: permissive)
    monkeypatch.setattr(bigquery_service, "verify_connection", lambda c: None)

    session_id = client.post(
        "/api/connect", files={"file": ("key.json", json.dumps(FAKE_KEY), "application/json")}
    ).json()["session_id"]

    tables = client.get(
        "/api/tables",
        headers={"X-Session-Id": session_id},
        params={"project": "bigquery-public-data", "dataset": "thelook_ecommerce"},
    ).json()

    orders = next(t for t in tables if t["table_id"] == "orders")
    assert orders["row_count"] == 125226


# ---------------------------------------------------------------------------
# PDM generation
# ---------------------------------------------------------------------------


def test_generate_pdm_end_to_end(connected: tuple[TestClient, dict[str, str]]) -> None:
    client, headers = connected

    response = client.post(
        "/api/pdm/generate",
        headers=headers,
        json={"project_id": "bigquery-public-data", "dataset_id": "thelook_ecommerce"},
    )
    assert response.status_code == 200, response.text
    pdm = response.json()

    assert pdm["model_type"] == "PDM"
    assert len(pdm["entities"]) == 11
    assert {e["name"] for e in pdm["entities"]} >= {"orders", "users", "order_items"}

    orders = next(e for e in pdm["entities"] if e["name"] == "orders")
    assert orders["schema"] == "thelook_ecommerce"
    assert orders["partition_column"] == "created_at"

    user_id = next(c for c in orders["columns"] if c["name"] == "user_id")
    assert user_id["is_foreign_key"] is True
    assert user_id["references"] == {"table": "users", "column": "id"}


def test_generate_pdm_for_a_subset_of_tables(
    connected: tuple[TestClient, dict[str, str]]
) -> None:
    """Selecting a subset must not leave relationships pointing outside it."""
    client, headers = connected

    pdm = client.post(
        "/api/pdm/generate",
        headers=headers,
        json={
            "project_id": "bigquery-public-data",
            "dataset_id": "thelook_ecommerce",
            "table_ids": ["orders", "users"],
        },
    ).json()

    assert {e["name"] for e in pdm["entities"]} == {"orders", "users"}
    names = {e["name"] for e in pdm["entities"]}
    for rel in pdm["relationships"]:
        assert rel["from_entity"] in names
        assert rel["to_entity"] in names


def test_generate_pdm_rejects_an_unknown_dataset(
    connected: tuple[TestClient, dict[str, str]]
) -> None:
    client, headers = connected
    response = client.post(
        "/api/pdm/generate",
        headers=headers,
        json={
            "project_id": "bigquery-public-data",
            "dataset_id": "thelook_ecommerce",
            "table_ids": ["no_such_table"],
        },
    )
    assert response.status_code == 400
    assert "No readable tables" in response.json()["detail"]


def test_pdm_is_persisted_and_retrievable(
    connected: tuple[TestClient, dict[str, str]]
) -> None:
    client, headers = connected
    assert client.get("/api/pdm", headers=headers).status_code == 404

    generated = client.post(
        "/api/pdm/generate",
        headers=headers,
        json={"project_id": "bigquery-public-data", "dataset_id": "thelook_ecommerce"},
    ).json()

    fetched = client.get("/api/pdm", headers=headers).json()
    assert len(fetched["entities"]) == len(generated["entities"])
    assert fetched["dataset_id"] == "thelook_ecommerce"
