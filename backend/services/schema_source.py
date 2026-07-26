"""Where schema metadata comes from.

Phase 1 read metadata straight off a BigQuery client. This milestone adds a
second origin — a ``.sql`` DDL file — so the tool works with no GCP account at
all, which is what makes the demo runnable out of the box.

The abstraction is deliberately thin. Everything downstream of ``introspect()``
(``inference.py``, ``pdm_builder.py``, the PDM router) already operates on
``RawTable`` + ``DeclaredConstraints`` rather than on anything BigQuery-shaped,
so a new source only has to produce those two things and the entire inference
and assembly layer is reused unchanged.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from models.schemas import DatasetInfo, ProjectInfo, TableInfo
from services import bigquery_service
from services.ddl_parser import ParsedDdl
from services.inference import DeclaredConstraints, RawTable


@runtime_checkable
class SchemaSource(Protocol):
    """A provider of table metadata and declared constraints."""

    kind: str
    project_id: str

    def list_projects(self) -> list[ProjectInfo]: ...

    def list_datasets(self, project_id: str) -> list[DatasetInfo]: ...

    def list_tables(self, project_id: str, dataset_id: str) -> list[TableInfo]: ...

    def introspect(
        self, project_id: str, dataset_id: str, table_ids: list[str] | None = None
    ) -> tuple[list[RawTable], DeclaredConstraints]: ...


class BigQuerySchemaSource:
    """Live BigQuery metadata, via a credentialed client."""

    kind = "bigquery"

    def __init__(self, client: object, project_id: str) -> None:
        self.client = client
        self.project_id = project_id

    def list_projects(self) -> list[ProjectInfo]:
        return bigquery_service.list_projects(self.client)  # type: ignore[arg-type]

    def list_datasets(self, project_id: str) -> list[DatasetInfo]:
        return bigquery_service.list_datasets(self.client, project_id)  # type: ignore[arg-type]

    def list_tables(self, project_id: str, dataset_id: str) -> list[TableInfo]:
        return bigquery_service.list_tables(self.client, project_id, dataset_id)  # type: ignore[arg-type]

    def introspect(
        self, project_id: str, dataset_id: str, table_ids: list[str] | None = None
    ) -> tuple[list[RawTable], DeclaredConstraints]:
        tables = bigquery_service.introspect_tables(
            self.client, project_id, dataset_id, table_ids  # type: ignore[arg-type]
        )
        constraints = bigquery_service.fetch_declared_constraints(
            self.client, project_id, dataset_id  # type: ignore[arg-type]
        )
        return tables, constraints


class DdlSchemaSource:
    """A parsed DDL script. No credentials, no network, no cost."""

    kind = "ddl"

    def __init__(self, parsed: ParsedDdl, *, filename: str | None = None) -> None:
        self.parsed = parsed
        self.filename = filename
        self.project_id = parsed.project or "ddl"
        self.dataset_id = parsed.dataset or "ddl"

    def list_projects(self) -> list[ProjectInfo]:
        return [ProjectInfo(project_id=self.project_id, friendly_name=self.filename)]

    def list_datasets(self, project_id: str) -> list[DatasetInfo]:
        return [DatasetInfo(dataset_id=self.dataset_id, location=None, friendly_name=None)]

    def list_tables(self, project_id: str, dataset_id: str) -> list[TableInfo]:
        # Row counts and modification times are properties of data, and a DDL
        # script describes only structure. Reporting None is honest; inventing
        # zeros would read as "this table is empty".
        return sorted(
            (
                TableInfo(
                    table_id=table.name,
                    table_type="TABLE",
                    row_count=None,
                    last_modified=None,
                    description=table.description,
                )
                for table in self.parsed.tables
            ),
            key=lambda t: t.table_id,
        )

    def introspect(
        self, project_id: str, dataset_id: str, table_ids: list[str] | None = None
    ) -> tuple[list[RawTable], DeclaredConstraints]:
        tables = self.parsed.to_raw_tables()
        constraints = self.parsed.to_declared_constraints()

        if table_ids:
            wanted = {t.lower() for t in table_ids}
            tables = [t for t in tables if t.name.lower() in wanted]
            # Drop constraints whose endpoints fall outside the selection, so a
            # partial selection cannot produce an edge to a missing entity.
            constraints = DeclaredConstraints(
                primary_keys={
                    name: cols
                    for name, cols in constraints.primary_keys.items()
                    if name in wanted
                },
                foreign_keys=[
                    fk
                    for fk in constraints.foreign_keys
                    if fk["from_table"].lower() in wanted and fk["to_table"].lower() in wanted
                ],
            )
        return tables, constraints
