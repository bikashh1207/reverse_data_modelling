"""Profile the data behind a model, and check what the schema only claims.

Every foreign key in the supplied warehouse is declared ``NOT ENFORCED``.
BigQuery accepts those constraints and then never validates them, so a model
that reports "12 foreign keys" is reporting an *intention*. Whether the rows
honour it is a separate question, and for a credit-risk warehouse it is the one
that matters: an exposure pointing at a facility that does not exist is a hole
in regulatory reporting, not a cosmetic defect.

Two implementations behind one protocol, mirroring the ``SchemaSource`` split
that already exists for metadata:

* :class:`CsvProfiler` — pandas over generated or exported CSVs, so profiling is
  demonstrable offline.
* :class:`BigQueryProfiler` — the same checks as aggregate SQL.

**Asymmetry worth stating plainly.** Observing nulls proves a column is
optional. Observing none proves nothing — it means this snapshot had none, not
that a constraint exists. So the profiler only ever *relaxes* an optionality
claim, never tightens one.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol, Sequence, runtime_checkable

from services.inference import is_audit_column
from models.schemas import (
    PDM,
    ColumnProfile,
    KeyProfile,
    KeyProvenance,
    ProfileEstimate,
    ProfileFinding,
    ProfileReport,
    RelationshipProfile,
    Severity,
)

logger = logging.getLogger(__name__)

# Constant-per-load by design; not worth reporting as "no information".
_LINEAGE_COLUMNS = frozenset({"source_system", "calculation_run_id", "reporting_currency"})


class ProfilingUnavailable(RuntimeError):
    """Raised when there is no data to profile."""


@runtime_checkable
class DataProfiler(Protocol):
    source: str

    def profile(self, pdm: PDM, *, sample_size: int | None = None) -> ProfileReport: ...

    def estimate(self, pdm: PDM) -> ProfileEstimate: ...


# ---------------------------------------------------------------------------
# CSV / local files
# ---------------------------------------------------------------------------


class CsvProfiler:
    """Profile a directory of CSVs named after their tables."""

    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        if not self.directory.is_dir():
            raise ProfilingUnavailable(f"{self.directory} is not a directory.")
        self.source = f"csv:{self.directory}"

    def _load(self, table: str) -> Any:
        import pandas as pd

        path = self.directory / f"{table}.csv"
        if not path.exists():
            return None
        # keep_default_na=False would hide the very nulls we are looking for,
        # so empty fields must stay NaN. dtype=str keeps IDs from being
        # silently coerced to floats, which would break every join below.
        return pd.read_csv(path, dtype=str, keep_default_na=True, na_values=[""])

    def estimate(self, pdm: PDM) -> ProfileEstimate:
        present = [e.name for e in pdm.entities if (self.directory / f"{e.name}.csv").exists()]
        return ProfileEstimate(
            source=self.source,
            table_count=len(present),
            query_count=0,
            # Reading local files costs nothing billable. Reporting 0 bytes
            # would imply a measured figure; None says "not applicable".
            estimated_bytes_scanned=None,
            note=f"Local CSVs — no query cost. {len(present)} of {len(pdm.entities)} tables found.",
        )

    def profile(self, pdm: PDM, *, sample_size: int | None = None) -> ProfileReport:
        frames: dict[str, Any] = {}
        for entity in pdm.entities:
            frame = self._load(entity.name)
            if frame is None:
                logger.info("No CSV for %s; skipping it in the profile.", entity.name)
                continue
            entity_cols = [c.name for c in entity.columns if not is_audit_column(c.name)]
            if entity_cols:
                matching_cols = [c for c in entity_cols if c in frame.columns]
                if len(matching_cols) / len(entity_cols) < 0.4:
                    logger.warning(
                        "CSV %s.csv does not match PDM entity %s schema; skipping.",
                        entity.name,
                        entity.name,
                    )
                    continue
            frames[entity.name] = frame.head(sample_size) if sample_size else frame


        if not frames:
            raise ProfilingUnavailable(
                f"No CSVs matching the model's tables were found in {self.directory}."
            )

        report = ProfileReport(
            generated_at=datetime.now(timezone.utc),
            source=self.source,
            row_counts={name: int(len(f)) for name, f in frames.items()},
        )

        for entity in pdm.entities:
            frame = frames.get(entity.name)
            if frame is None:
                continue
            rows = int(len(frame))

            for column in entity.columns:
                if column.name not in frame.columns:
                    continue
                series = frame[column.name]
                report.columns.append(
                    ColumnProfile(
                        table=entity.name,
                        column=column.name,
                        row_count=rows,
                        null_count=int(series.isna().sum()),
                        distinct_count=int(series.dropna().nunique()),
                    )
                )

            keys = [c.name for c in entity.primary_keys]
            if keys and all(k in frame.columns for k in keys):
                subset = frame[keys].dropna()
                report.keys.append(
                    KeyProfile(
                        table=entity.name,
                        columns=keys,
                        row_count=int(len(subset)),
                        distinct_count=int(len(subset.drop_duplicates())),
                    )
                )

        for rel in pdm.relationships:
            child = frames.get(rel.from_entity)
            parent = frames.get(rel.to_entity)
            if child is None or parent is None:
                continue
            if rel.from_column not in child.columns or rel.to_column not in parent.columns:
                continue

            child_values = child[rel.from_column]
            present = child_values.dropna()
            parent_values = set(parent[rel.to_column].dropna())

            orphan_mask = ~present.isin(parent_values)
            counts = present.value_counts()

            report.relationships.append(
                RelationshipProfile(
                    from_entity=rel.from_entity,
                    from_column=rel.from_column,
                    to_entity=rel.to_entity,
                    to_column=rel.to_column,
                    child_row_count=int(len(child_values)),
                    null_count=int(child_values.isna().sum()),
                    orphan_count=int(orphan_mask.sum()),
                    max_children_per_parent=int(counts.max()) if len(counts) else 0,
                )
            )

        report.findings = derive_findings(report, pdm)
        return report


# ---------------------------------------------------------------------------
# BigQuery
# ---------------------------------------------------------------------------


class BigQueryProfiler:
    """Profile a live dataset with aggregate SQL.

    One query per table for column statistics, and one anti-join per foreign
    key. Cheap on a schema this size, but not free and not metadata-only like
    the rest of the tool — which is why profiling is a separate, opt-in call
    rather than part of PDM generation.
    """

    def __init__(self, client: Any, project_id: str, dataset_id: str) -> None:
        self.client = client
        self.project_id = project_id
        self.dataset_id = dataset_id
        self.source = f"bigquery:{project_id}.{dataset_id}"

    def _table(self, name: str) -> str:
        return f"`{self.project_id}.{self.dataset_id}.{name}`"

    def _query(self, sql: str) -> list[dict[str, Any]]:
        return [dict(row) for row in self.client.query(sql).result()]

    def estimate(self, pdm: PDM) -> ProfileEstimate:
        """Cost the run from table sizes and the number of passes over each.

        An upper bound, and deliberately so. BigQuery bills for the columns a
        query actually references, while this counts whole tables, so the real
        figure lands under it — which is the right direction for a number
        someone is about to approve.
        """
        sizes: dict[str, int] = {}
        for entity in pdm.entities:
            try:
                table = self.client.get_table(f"{self.project_id}.{self.dataset_id}.{entity.name}")
                sizes[entity.name] = int(getattr(table, "num_bytes", 0) or 0)
            except Exception as exc:  # noqa: BLE001 - an unsized table must not block the estimate
                logger.warning("Could not size %s: %s", entity.name, exc)
                sizes[entity.name] = 0

        passes: dict[str, int] = {}
        queries = 0
        for entity in pdm.entities:
            passes[entity.name] = passes.get(entity.name, 0) + 1  # column statistics
            queries += 1
            if entity.primary_keys:
                passes[entity.name] = passes.get(entity.name, 0) + 1  # uniqueness
                queries += 1
        for rel in pdm.relationships:
            # The anti-join reads both sides; the fan-out query reads the child again.
            passes[rel.from_entity] = passes.get(rel.from_entity, 0) + 2
            passes[rel.to_entity] = passes.get(rel.to_entity, 0) + 1
            queries += 2

        total = sum(sizes.get(name, 0) * count for name, count in passes.items())
        return ProfileEstimate(
            source=self.source,
            table_count=len(pdm.entities),
            query_count=queries,
            estimated_bytes_scanned=total,
            note=(
                "Upper bound: counts full-table scans, while BigQuery bills only the "
                "columns each query references."
            ),
        )

    def profile(self, pdm: PDM, *, sample_size: int | None = None) -> ProfileReport:
        report = ProfileReport(
            generated_at=datetime.now(timezone.utc),
            source=self.source,
        )
        limit = f" LIMIT {int(sample_size)}" if sample_size else ""

        for entity in pdm.entities:
            # Column stats in a single pass per table rather than one query per
            # column: same information, one scan instead of thirty.
            selects = ["COUNT(*) AS row_count"]
            for index, column in enumerate(entity.columns):
                if "." in column.name:
                    continue  # nested leaf; the parent RECORD is enough here
                selects.append(f"COUNTIF(`{column.name}` IS NULL) AS null_{index}")
                selects.append(f"COUNT(DISTINCT `{column.name}`) AS distinct_{index}")

            sql = f"SELECT {', '.join(selects)} FROM (SELECT * FROM {self._table(entity.name)}{limit})"
            try:
                stats = self._query(sql)[0]
            except Exception as exc:  # noqa: BLE001 - one bad table must not sink the run
                logger.warning("Could not profile %s: %s", entity.name, exc)
                continue

            rows = int(stats.get("row_count", 0))
            report.row_counts[entity.name] = rows
            for index, column in enumerate(entity.columns):
                if f"null_{index}" not in stats:
                    continue
                report.columns.append(
                    ColumnProfile(
                        table=entity.name,
                        column=column.name,
                        row_count=rows,
                        null_count=int(stats[f"null_{index}"] or 0),
                        distinct_count=int(stats[f"distinct_{index}"] or 0),
                    )
                )

            keys = [c.name for c in entity.primary_keys]
            if keys:
                key_list = ", ".join(f"`{k}`" for k in keys)
                where = " AND ".join(f"`{k}` IS NOT NULL" for k in keys)
                try:
                    result = self._query(
                        f"SELECT COUNT(*) AS n, COUNT(DISTINCT TO_JSON_STRING(STRUCT({key_list}))) AS d "
                        f"FROM {self._table(entity.name)} WHERE {where}"
                    )[0]
                    report.keys.append(
                        KeyProfile(
                            table=entity.name,
                            columns=keys,
                            row_count=int(result["n"] or 0),
                            distinct_count=int(result["d"] or 0),
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Could not check the key on %s: %s", entity.name, exc)

        for rel in pdm.relationships:
            sql = f"""
                SELECT
                  COUNT(*) AS child_rows,
                  COUNTIF(c.`{rel.from_column}` IS NULL) AS null_count,
                  COUNTIF(c.`{rel.from_column}` IS NOT NULL AND p.`{rel.to_column}` IS NULL) AS orphans
                FROM {self._table(rel.from_entity)} AS c
                LEFT JOIN (SELECT DISTINCT `{rel.to_column}` FROM {self._table(rel.to_entity)}) AS p
                  ON c.`{rel.from_column}` = p.`{rel.to_column}`
            """
            fanout_sql = f"""
                SELECT MAX(n) AS max_children FROM (
                  SELECT COUNT(*) AS n FROM {self._table(rel.from_entity)}
                  WHERE `{rel.from_column}` IS NOT NULL GROUP BY `{rel.from_column}`
                )
            """
            try:
                stats = self._query(sql)[0]
                fanout = self._query(fanout_sql)[0]
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Could not check %s.%s -> %s.%s: %s",
                    rel.from_entity, rel.from_column, rel.to_entity, rel.to_column, exc,
                )
                continue

            report.relationships.append(
                RelationshipProfile(
                    from_entity=rel.from_entity,
                    from_column=rel.from_column,
                    to_entity=rel.to_entity,
                    to_column=rel.to_column,
                    child_row_count=int(stats["child_rows"] or 0),
                    null_count=int(stats["null_count"] or 0),
                    orphan_count=int(stats["orphans"] or 0),
                    max_children_per_parent=int(fanout["max_children"] or 0),
                )
            )

        report.findings = derive_findings(report, pdm)
        return report


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------


def derive_findings(report: ProfileReport, pdm: PDM) -> list[ProfileFinding]:
    """Turn raw counts into statements a reviewer can act on."""
    findings: list[ProfileFinding] = []

    for rel in report.relationships:
        if rel.orphan_count:
            findings.append(
                ProfileFinding(
                    severity=Severity.ERROR,
                    target=f"{rel.from_entity}.{rel.from_column}",
                    message=(
                        f"{rel.orphan_count:,} of {rel.child_row_count:,} rows reference a "
                        f"{rel.to_entity} that does not exist. The constraint is declared "
                        "NOT ENFORCED, so nothing prevented this."
                    ),
                )
            )
        if rel.child_row_count and rel.max_children_per_parent == 1:
            declared = next(
                (
                    r
                    for r in pdm.relationships
                    if r.from_entity == rel.from_entity and r.from_column == rel.from_column
                ),
                None,
            )
            if declared is not None and declared.type.value == "one-to-many":
                findings.append(
                    ProfileFinding(
                        severity=Severity.INFO,
                        target=f"{rel.from_entity}.{rel.from_column}",
                        message=(
                            "Modelled one-to-many, but no parent has more than one child in "
                            "this snapshot — it behaves as one-to-one. The model is left as "
                            "declared, since the constraint still permits many."
                        ),
                    )
                )
        if rel.max_children_per_parent > 1:
            declared = next(
                (
                    r
                    for r in pdm.relationships
                    if r.from_entity == rel.from_entity and r.from_column == rel.from_column
                ),
                None,
            )
            if declared is not None and declared.type.value == "one-to-one":
                findings.append(
                    ProfileFinding(
                        severity=Severity.WARNING,
                        target=f"{rel.from_entity}.{rel.from_column}",
                        message=(
                            f"Modelled one-to-one, but one {rel.to_entity} has "
                            f"{rel.max_children_per_parent:,} children. The data contradicts "
                            "the model; the relationship is one-to-many."
                        ),
                    )
                )

    for key in report.keys:
        if not key.is_unique:
            findings.append(
                ProfileFinding(
                    severity=Severity.ERROR,
                    target=f"{key.table}.{'+'.join(key.columns)}",
                    message=(
                        f"{key.duplicate_count:,} duplicate primary key value(s) across "
                        f"{key.row_count:,} rows. The key is declared NOT ENFORCED."
                    ),
                )
            )

    for column in report.columns:
        if not column.observed_nullable:
            continue
        entity = pdm.entity(column.table)
        model_column = entity.column(column.column) if entity else None
        if model_column is not None and model_column.is_primary_key:
            findings.append(
                ProfileFinding(
                    severity=Severity.ERROR,
                    target=f"{column.table}.{column.column}",
                    message=(
                        f"{column.null_count:,} null values in a primary key column "
                        f"({column.null_fraction:.1%} of rows)."
                    ),
                )
            )

    for column in report.columns:
        if not column.row_count or column.distinct_count != 1 or column.observed_nullable:
            continue
        # Lineage and audit columns are constant per feed by design, so
        # reporting them would bury the real findings under noise.
        if is_audit_column(column.column) or column.column.casefold() in _LINEAGE_COLUMNS:
            continue
        findings.append(
            ProfileFinding(
                severity=Severity.INFO,
                target=f"{column.table}.{column.column}",
                message=(
                    f"Only one distinct value across {column.row_count:,} rows — the column "
                    "carries no information as loaded."
                ),
            )
        )

    findings.sort(key=lambda f: (["error", "warning", "info"].index(f.severity.value), f.target))
    return findings


def reconcile_with_glossary(
    report: ProfileReport, glossary_columns: Sequence[Any]
) -> list[ProfileFinding]:
    """Flag columns the glossary calls mandatory that contain nulls.

    A disagreement between documentation and data is exactly the kind of thing
    a reverse-modelling exercise exists to surface, and the data wins.
    """
    findings: list[ProfileFinding] = []
    for entry in glossary_columns:
        column_name = getattr(entry, "physical_column", "")
        table_name = getattr(entry, "table_name", "")
        if not column_name or getattr(entry, "nullable", True):
            continue
        profile = report.column(table_name, column_name)
        if profile is None or not profile.observed_nullable:
            continue
        findings.append(
            ProfileFinding(
                severity=Severity.WARNING,
                target=f"{table_name}.{column_name}",
                message=(
                    f"Glossary marks this mandatory, but {profile.null_count:,} rows "
                    f"({profile.null_fraction:.1%}) are null."
                ),
            )
        )
    return findings


# ---------------------------------------------------------------------------
# Applying a profile back onto a model
# ---------------------------------------------------------------------------


def apply_profile(pdm: PDM, report: ProfileReport) -> PDM:
    """Return a copy of the PDM annotated with what the data showed.

    Only widenings are applied, on both axes, for the same reason:

    * A column with observed nulls becomes NULLABLE. A column without them is
      left alone — an absence of nulls in one snapshot is not a constraint.
    * A relationship with more than one child per parent becomes one-to-many. A
      relationship with at most one child is left as declared, because a
      snapshot that happens to be 1:1 does not establish that the constraint
      forbids many. That observation is reported as a finding instead, which
      is where a judgement call belongs.
    """
    annotated = pdm.model_copy(deep=True)

    for entity in annotated.entities:
        entity.row_count = report.row_counts.get(entity.name, entity.row_count)
        for column in entity.columns:
            profile = report.column(entity.name, column.name)
            if profile is not None and profile.observed_nullable:
                column.mode = column.mode.__class__("NULLABLE")
                if column.is_primary_key or column.is_foreign_key:
                    column.key_provenance = KeyProvenance.PROFILED

    for relationship in annotated.relationships:
        observed = report.relationship(relationship.from_entity, relationship.from_column)
        if observed is None or not observed.child_row_count:
            continue
        if (
            observed.max_children_per_parent > 1
            and relationship.type.value == "one-to-one"
        ):
            relationship.type = relationship.type.__class__("one-to-many")
            relationship.provenance = KeyProvenance.PROFILED

    return annotated
