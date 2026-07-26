"""BigQuery connection and schema introspection.

All the network I/O lives here; the reasoning about what the metadata *means*
lives in :mod:`services.inference` and :mod:`services.pdm_builder`.

Introspection is metadata-only wherever possible (``get_table`` costs nothing
and scans nothing). The two places we do run a query — declared constraints and
row counts — are both optional enrichments wrapped in ``try/except``: a service
account that can read schemas but cannot run jobs still gets a complete PDM,
just with heuristic keys and no row counts, rather than a hard failure.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from google.api_core import exceptions as gcloud_exceptions
from google.cloud import bigquery
from google.oauth2 import service_account

from config import settings
from models.schemas import DatasetInfo, PDM, ProjectInfo, TableInfo
from services.inference import DeclaredConstraints, RawTable, flatten_schema_fields
from services.pdm_builder import assemble_pdm

logger = logging.getLogger(__name__)

# Read-only scope: this tool never writes to the warehouse, so it should not
# ask for the ability to.
BIGQUERY_SCOPES = ("https://www.googleapis.com/auth/bigquery.readonly",)


class BigQueryConnectionError(RuntimeError):
    """Raised when credentials are structurally valid but unusable."""


# ---------------------------------------------------------------------------
# Connection
# ---------------------------------------------------------------------------


def build_client(service_account_info: dict[str, Any]) -> bigquery.Client:
    """Create a BigQuery client from a validated service-account mapping."""
    try:
        credentials = service_account.Credentials.from_service_account_info(
            service_account_info, scopes=list(BIGQUERY_SCOPES)
        )
    except (ValueError, KeyError) as exc:
        # The message from google.auth can echo key material, so it is not
        # propagated verbatim.
        raise BigQueryConnectionError(
            "Could not build credentials from this service-account key. "
            "Check that the file is an unmodified JSON key downloaded from GCP."
        ) from exc

    return bigquery.Client(
        project=service_account_info.get("project_id"),
        credentials=credentials,
    )


def verify_connection(client: bigquery.Client) -> None:
    """Prove the credentials actually work before minting a session.

    Tries the cheapest call first. ``list_projects`` needs no dataset-level
    grant; if the key is scoped so tightly that even that is denied, listing
    datasets in its own project is accepted as proof of life.
    """
    try:
        next(iter(client.list_projects(max_results=1)), None)
        return
    except gcloud_exceptions.Forbidden:
        pass
    except gcloud_exceptions.GoogleAPICallError as exc:
        raise BigQueryConnectionError(f"BigQuery rejected the credentials: {exc.message}") from exc

    try:
        next(iter(client.list_datasets(max_results=1)), None)
    except gcloud_exceptions.GoogleAPICallError as exc:
        raise BigQueryConnectionError(
            "Credentials loaded, but BigQuery denied both projects.list and datasets.list. "
            "Grant the service account at least roles/bigquery.metadataViewer."
        ) from exc


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


def list_projects(client: bigquery.Client) -> list[ProjectInfo]:
    """List accessible projects, falling back to the key's own project.

    ``projects.list`` requires the Resource Manager grant, which many
    least-privilege service accounts do not have. Losing the picker is not a
    reason to fail the request — the account's own project is always a valid
    starting point.
    """
    try:
        return [
            ProjectInfo(project_id=p.project_id, friendly_name=p.friendly_name)
            for p in client.list_projects()
        ]
    except gcloud_exceptions.GoogleAPICallError as exc:
        logger.warning("projects.list unavailable (%s); falling back to the key's own project", exc.code)
        if client.project:
            return [ProjectInfo(project_id=client.project, friendly_name=None)]
        return []


def list_datasets(client: bigquery.Client, project_id: str) -> list[DatasetInfo]:
    try:
        datasets = list(client.list_datasets(project=project_id))
    except gcloud_exceptions.NotFound as exc:
        raise BigQueryConnectionError(f"Project '{project_id}' not found or not visible.") from exc
    except gcloud_exceptions.Forbidden as exc:
        raise BigQueryConnectionError(
            f"Access denied listing datasets in '{project_id}'. "
            "The service account needs roles/bigquery.metadataViewer on that project."
        ) from exc

    results: list[DatasetInfo] = []
    for item in datasets:
        results.append(
            DatasetInfo(
                dataset_id=item.dataset_id,
                location=getattr(item, "location", None),
                friendly_name=getattr(item, "friendly_name", None),
            )
        )
    return sorted(results, key=lambda d: d.dataset_id)


def list_tables(client: bigquery.Client, project_id: str, dataset_id: str) -> list[TableInfo]:
    """List tables with row counts and last-modified timestamps.

    The listing itself is a free metadata call. Row counts come from a single
    cheap ``__TABLES__`` query rather than one ``get_table`` per table, which
    on a wide dataset is the difference between one round-trip and hundreds.
    """
    dataset_ref = bigquery.DatasetReference(project_id, dataset_id)
    try:
        items = list(client.list_tables(dataset_ref))
    except gcloud_exceptions.NotFound as exc:
        raise BigQueryConnectionError(f"Dataset '{project_id}.{dataset_id}' not found.") from exc
    except gcloud_exceptions.Forbidden as exc:
        raise BigQueryConnectionError(
            f"Access denied listing tables in '{project_id}.{dataset_id}'."
        ) from exc

    stats = _fetch_table_stats(client, project_id, dataset_id)

    tables: list[TableInfo] = []
    for item in items:
        row_count, last_modified = stats.get(item.table_id, (None, None))
        tables.append(
            TableInfo(
                table_id=item.table_id,
                table_type=str(getattr(item, "table_type", "TABLE") or "TABLE"),
                row_count=row_count,
                last_modified=last_modified,
            )
        )
    return sorted(tables, key=lambda t: t.table_id)


def _fetch_table_stats(
    client: bigquery.Client, project_id: str, dataset_id: str
) -> dict[str, tuple[int | None, datetime | None]]:
    """Row count and last-modified per table. Best-effort."""
    query = f"""
        SELECT table_id, row_count, TIMESTAMP_MILLIS(last_modified_time) AS last_modified
        FROM `{project_id}.{dataset_id}.__TABLES__`
    """
    try:
        rows = client.query(query).result()
        return {row["table_id"]: (row["row_count"], row["last_modified"]) for row in rows}
    except Exception as exc:  # noqa: BLE001 - enrichment only, never fatal
        logger.info(
            "Row counts unavailable for %s.%s (%s). The table list will omit them.",
            project_id,
            dataset_id,
            type(exc).__name__,
        )
        return {}


# ---------------------------------------------------------------------------
# Introspection
# ---------------------------------------------------------------------------


def introspect_tables(
    client: bigquery.Client,
    project_id: str,
    dataset_id: str,
    table_ids: list[str] | None = None,
) -> list[RawTable]:
    """Read full schema metadata for the selected tables."""
    dataset_ref = bigquery.DatasetReference(project_id, dataset_id)

    selected = list(table_ids or [])
    if not selected:
        selected = [t.table_id for t in client.list_tables(dataset_ref)]

    if len(selected) > settings.max_tables_per_pdm:
        raise BigQueryConnectionError(
            f"Selected {len(selected)} tables, which is above the configured limit of "
            f"{settings.max_tables_per_pdm}. Narrow the selection, or raise "
            "MAX_TABLES_PER_PDM if you really mean it."
        )

    raw_tables: list[RawTable] = []
    for table_id in selected:
        try:
            table = client.get_table(dataset_ref.table(table_id))
        except gcloud_exceptions.NotFound:
            logger.warning("Skipping '%s': not found in %s.%s", table_id, project_id, dataset_id)
            continue
        except gcloud_exceptions.Forbidden:
            logger.warning("Skipping '%s': access denied", table_id)
            continue
        raw_tables.append(_to_raw_table(table, dataset_id))

    return raw_tables


def _to_raw_table(table: Any, dataset_id: str) -> RawTable:
    partition_column: str | None = None
    time_partitioning = getattr(table, "time_partitioning", None)
    if time_partitioning is not None:
        # A None field on time partitioning means the table is partitioned by
        # ingestion time, which BigQuery exposes as the _PARTITIONTIME pseudo-column.
        partition_column = getattr(time_partitioning, "field", None) or "_PARTITIONTIME"
    else:
        range_partitioning = getattr(table, "range_partitioning", None)
        if range_partitioning is not None:
            partition_column = getattr(range_partitioning, "field", None)

    return RawTable(
        name=table.table_id,
        dataset=dataset_id,
        columns=flatten_schema_fields(table.schema or []),
        partition_column=partition_column,
        clustering_fields=list(getattr(table, "clustering_fields", None) or []),
        row_count=getattr(table, "num_rows", None),
        last_modified=getattr(table, "modified", None),
    )


def fetch_declared_constraints(
    client: bigquery.Client, project_id: str, dataset_id: str
) -> DeclaredConstraints:
    """Read declared (unenforced) PK/FK constraints from INFORMATION_SCHEMA.

    Best-effort: many datasets declare none, some service accounts cannot run
    query jobs, and older regions may not expose the views at all. Any failure
    degrades to "no declared constraints", and inference falls back to naming
    heuristics.
    """
    constraints = DeclaredConstraints()

    key_columns_sql = f"""
        SELECT
            tc.constraint_name,
            tc.constraint_type,
            kcu.table_name,
            kcu.column_name,
            kcu.ordinal_position
        FROM `{project_id}.{dataset_id}.INFORMATION_SCHEMA.TABLE_CONSTRAINTS` AS tc
        JOIN `{project_id}.{dataset_id}.INFORMATION_SCHEMA.KEY_COLUMN_USAGE` AS kcu
          ON tc.constraint_catalog = kcu.constraint_catalog
         AND tc.constraint_schema  = kcu.constraint_schema
         AND tc.constraint_name    = kcu.constraint_name
        WHERE tc.constraint_type IN ('PRIMARY KEY', 'FOREIGN KEY')
        ORDER BY tc.constraint_name, kcu.ordinal_position
    """
    referenced_sql = f"""
        SELECT constraint_name, table_name, column_name
        FROM `{project_id}.{dataset_id}.INFORMATION_SCHEMA.CONSTRAINT_COLUMN_USAGE`
    """

    try:
        key_rows = list(client.query(key_columns_sql).result())
        referenced_rows = list(client.query(referenced_sql).result())
    except Exception as exc:  # noqa: BLE001 - optional enrichment
        logger.info(
            "Declared constraints unavailable for %s.%s (%s); using name-based inference only.",
            project_id,
            dataset_id,
            type(exc).__name__,
        )
        return constraints

    local_by_constraint: dict[str, list[dict[str, Any]]] = {}
    constraint_type: dict[str, str] = {}
    for row in key_rows:
        name = row["constraint_name"]
        constraint_type[name] = row["constraint_type"]
        local_by_constraint.setdefault(name, []).append(
            {"table": row["table_name"], "column": row["column_name"]}
        )

    referenced_by_constraint: dict[str, list[dict[str, Any]]] = {}
    for row in referenced_rows:
        referenced_by_constraint.setdefault(row["constraint_name"], []).append(
            {"table": row["table_name"], "column": row["column_name"]}
        )

    for name, columns in local_by_constraint.items():
        if constraint_type.get(name) == "PRIMARY KEY":
            table_name = columns[0]["table"].lower()
            # Already ordered by ordinal_position, so composite keys keep their order.
            constraints.primary_keys[table_name] = [c["column"] for c in columns]
            continue

        referenced = referenced_by_constraint.get(name, [])
        if len(columns) != 1 or len(referenced) != 1:
            # CONSTRAINT_COLUMN_USAGE carries no ordinal position, so the
            # column pairing for a composite foreign key is ambiguous. Rather
            # than guess a pairing and emit a wrong relationship, skip it and
            # let the naming heuristics have a go.
            logger.info("Skipping composite foreign key %r: column pairing is ambiguous.", name)
            continue

        constraints.foreign_keys.append(
            {
                "from_table": columns[0]["table"],
                "from_column": columns[0]["column"],
                "to_table": referenced[0]["table"],
                "to_column": referenced[0]["column"],
            }
        )

    return constraints


def generate_pdm(
    client: bigquery.Client,
    project_id: str,
    dataset_id: str,
    table_ids: list[str] | None = None,
) -> PDM:
    """Full PDM pipeline: introspect, read constraints, infer, assemble."""
    tables = introspect_tables(client, project_id, dataset_id, table_ids)
    if not tables:
        raise BigQueryConnectionError(
            f"No readable tables found in {project_id}.{dataset_id} for the given selection."
        )
    declared = fetch_declared_constraints(client, project_id, dataset_id)
    return assemble_pdm(tables, declared, project_id=project_id, dataset_id=dataset_id)
