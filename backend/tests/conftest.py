"""Shared test fixtures.

Everything here runs offline. The BigQuery client is replaced by a double that
serves the recorded schema in ``fixtures/thelook_schema.json``, so the real
introspection -> inference -> assembly path is exercised end to end without
credentials or a network.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import pytest
from google.api_core import exceptions as gcloud_exceptions
from google.cloud import bigquery

from services.inference import DeclaredConstraints, RawColumn, RawTable
from services.session_store import store

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "thelook_schema.json"


@pytest.fixture(scope="session")
def schema_fixture() -> dict[str, Any]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def raw_tables(schema_fixture: dict[str, Any]) -> list[RawTable]:
    dataset = schema_fixture["dataset"]
    return [
        RawTable(
            name=spec["name"],
            dataset=dataset,
            columns=[
                RawColumn(
                    name=col["name"],
                    data_type=col["type"],
                    mode=col.get("mode", "NULLABLE"),
                    description=col.get("description"),
                )
                for col in spec["columns"]
            ],
            partition_column=spec.get("partition_column"),
            clustering_fields=spec.get("clustering_fields", []),
            row_count=spec.get("row_count"),
            last_modified=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        for spec in schema_fixture["tables"]
    ]


@pytest.fixture
def no_constraints() -> DeclaredConstraints:
    """The common case: a dataset that declares no PK/FK constraints."""
    return DeclaredConstraints()


# ---------------------------------------------------------------------------
# BigQuery test double
# ---------------------------------------------------------------------------


class _FakeTable:
    """Stands in for ``google.cloud.bigquery.Table``."""

    def __init__(self, spec: dict[str, Any]) -> None:
        self.table_id = spec["name"]
        self.schema = [
            bigquery.SchemaField(
                name=col["name"],
                field_type=col["type"],
                mode=col.get("mode", "NULLABLE"),
                description=col.get("description"),
                fields=tuple(
                    bigquery.SchemaField(
                        name=sub["name"],
                        field_type=sub["type"],
                        mode=sub.get("mode", "NULLABLE"),
                    )
                    for sub in col.get("fields", [])
                ),
            )
            for col in spec["columns"]
        ]
        partition_column = spec.get("partition_column")
        self.time_partitioning = (
            bigquery.TimePartitioning(field=partition_column) if partition_column else None
        )
        self.range_partitioning = None
        self.clustering_fields = spec.get("clustering_fields") or None
        self.num_rows = spec.get("row_count")
        self.modified = datetime(2026, 1, 1, tzinfo=timezone.utc)


class _FakeTableListItem:
    def __init__(self, table_id: str) -> None:
        self.table_id = table_id
        self.table_type = "TABLE"


class FakeBigQueryClient:
    """A BigQuery client double backed by the recorded fixture.

    ``queries_fail`` reproduces the very common real-world case of a service
    account that can read schemas but cannot run query jobs, which is what the
    graceful-degradation paths in ``bigquery_service`` exist to handle.
    """

    def __init__(self, schema_fixture: dict[str, Any], *, queries_fail: bool = True) -> None:
        self.project = schema_fixture["project"]
        self.dataset_id = schema_fixture["dataset"]
        self._specs = {spec["name"]: spec for spec in schema_fixture["tables"]}
        self.queries_fail = queries_fail
        self.query_calls: list[str] = []

    def list_projects(self, max_results: int | None = None) -> list[Any]:
        item = type("P", (), {"project_id": self.project, "friendly_name": "Fixture Project"})()
        return [item]

    def list_datasets(self, project: str | None = None, max_results: int | None = None) -> list[Any]:
        item = type(
            "D", (), {"dataset_id": self.dataset_id, "location": "US", "friendly_name": None}
        )()
        return [item]

    def list_tables(self, dataset_ref: Any) -> list[_FakeTableListItem]:
        return [_FakeTableListItem(name) for name in self._specs]

    def get_table(self, table_ref: Any) -> _FakeTable:
        table_id = getattr(table_ref, "table_id", str(table_ref))
        if table_id not in self._specs:
            raise gcloud_exceptions.NotFound(f"Table {table_id} not found")
        return _FakeTable(self._specs[table_id])

    def query(self, sql: str, *args: Any, **kwargs: Any) -> Any:
        self.query_calls.append(sql)
        if self.queries_fail:
            raise gcloud_exceptions.Forbidden("Service account cannot run query jobs")

        rows: list[dict[str, Any]] = []
        if "__TABLES__" in sql:
            rows = [
                {
                    "table_id": name,
                    "row_count": spec.get("row_count"),
                    "last_modified": datetime(2026, 1, 1, tzinfo=timezone.utc),
                }
                for name, spec in self._specs.items()
            ]
        return type("Result", (), {"result": lambda self, _rows=rows: iter(_rows)})()


@pytest.fixture
def fake_client(schema_fixture: dict[str, Any]) -> FakeBigQueryClient:
    return FakeBigQueryClient(schema_fixture)


# ---------------------------------------------------------------------------
# Isolated database
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def temp_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point the shared session store at a throwaway SQLite file.

    Every module imports the same ``store`` singleton, so patching the instance
    attribute redirects all of them at once.
    """
    monkeypatch.setattr(store, "_db_path", tmp_path / "test_sessions.db")
    store.init_db()
    yield
    store._live.clear()


# ---------------------------------------------------------------------------
# Credit-risk models
#
# Built once per test session from the committed DDL and glossary. They are the
# real artifacts the tool produces, not hand-written stubs, so a test that
# passes against them is a test that passes against what ships.
# ---------------------------------------------------------------------------

DDL_PATH = Path(__file__).resolve().parent.parent / "data" / "ddl" / "credit_risk.sql"
GLOSSARY_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "glossary" / "credit_risk_glossary.csv"
)


@pytest.fixture(scope="session")
def credit_risk_glossary() -> tuple[list[Any], list[Any]]:
    from services import glossary_service

    _, columns, terms, _ = glossary_service.ingest(
        GLOSSARY_PATH.read_bytes(), GLOSSARY_PATH.name
    )
    return columns, terms


@pytest.fixture(scope="session")
def credit_risk_glossary_columns(credit_risk_glossary) -> list[Any]:
    return credit_risk_glossary[0]


@pytest.fixture(scope="session")
def credit_risk_pdm() -> Any:
    from services.ddl_parser import parse_ddl_file
    from services.pdm_builder import assemble_pdm

    parsed = parse_ddl_file(DDL_PATH)
    return assemble_pdm(
        parsed.to_raw_tables(),
        parsed.to_declared_constraints(),
        project_id=parsed.project,
        dataset_id=parsed.dataset,
    )


@pytest.fixture(scope="session")
def credit_risk_ldm(credit_risk_pdm, credit_risk_glossary) -> Any:
    from services import model_rules

    columns, terms = credit_risk_glossary
    return model_rules.build_ldm(credit_risk_pdm, columns, terms)


@pytest.fixture(scope="session")
def credit_risk_cdm(credit_risk_ldm, credit_risk_glossary) -> Any:
    from services import model_rules

    return model_rules.build_cdm(credit_risk_ldm, credit_risk_glossary[1])


# ---------------------------------------------------------------------------
# API sessions
# ---------------------------------------------------------------------------


@pytest.fixture
def ddl_session_client(tmp_path: Path):
    """A TestClient with a DDL session that already has all three models."""
    from fastapi.testclient import TestClient

    from main import app

    client = TestClient(app)
    response = client.post(
        "/api/connect/ddl",
        files={"file": ("credit_risk.sql", DDL_PATH.read_bytes(), "application/sql")},
    )
    assert response.status_code == 200, response.text
    headers = {"X-Session-Id": response.json()["session_id"]}

    client.post(
        "/api/glossary/upload",
        headers=headers,
        files={"file": ("glossary.csv", GLOSSARY_PATH.read_bytes(), "text/csv")},
    )
    client.post(
        "/api/pdm/generate",
        headers=headers,
        json={
            "project_id": "automated-data-modeling",
            "dataset_id": "reverse_data_modelling_poc",
        },
    )
    client.post("/api/ldm/generate", headers=headers)
    client.post("/api/cdm/generate", headers=headers)
    return client, headers


@pytest.fixture
def ddl_session_empty():
    """A DDL session with nothing generated yet."""
    from fastapi.testclient import TestClient

    from main import app

    client = TestClient(app)
    response = client.post(
        "/api/connect/ddl",
        files={"file": ("credit_risk.sql", DDL_PATH.read_bytes(), "application/sql")},
    )
    assert response.status_code == 200, response.text
    return client, {"X-Session-Id": response.json()["session_id"]}
