"""Profiler tests.

The load-bearing assertion in this file is that the profiler finds *exactly*
the defects the generator injected — not "some", not "at least one". A check
that returns a non-empty list looks identical whether it is counting orphans or
counting rows; only matching the count against a known injection distinguishes
a working check from a plausible one.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pytest

from models.schemas import (
    PDM,
    ColumnProfile,
    KeyProvenance,
    ProfileReport,
    RelationshipProfile,
    Severity,
)
from services import profiler
from services.profiler import CsvProfiler, ProfilingUnavailable

DEMO_DIR = Path(__file__).resolve().parent.parent / "data" / "demo"
DEFECTS_PATH = DEMO_DIR / "_defects.json"

needs_demo_data = pytest.mark.skipif(
    not DEFECTS_PATH.exists(),
    reason="Run scripts/generate_demo_data.py to produce the CSVs this exercises.",
)


@pytest.fixture(scope="session")
def injected_defects() -> dict:
    return json.loads(DEFECTS_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def demo_report(credit_risk_pdm: PDM) -> ProfileReport:
    return CsvProfiler(DEMO_DIR).profile(credit_risk_pdm)


# ---------------------------------------------------------------------------
# Finding what was planted
# ---------------------------------------------------------------------------


@needs_demo_data
def test_orphan_counts_match_what_was_injected(demo_report, injected_defects) -> None:
    injected = injected_defects["orphan_foreign_keys"]
    assert injected, "the generator recorded no orphans, so this proves nothing"

    for target, expected in injected.items():
        table, column = target.split(".")
        observed = demo_report.relationship(table, column)
        assert observed is not None, f"{target} was never profiled"
        assert observed.orphan_count == expected


@needs_demo_data
def test_duplicate_key_counts_match_what_was_injected(demo_report, injected_defects) -> None:
    for target, expected in injected_defects["duplicate_primary_keys"].items():
        table, column = target.split(".")
        key = next((k for k in demo_report.keys if k.table == table), None)
        assert key is not None, f"{table} has no profiled key"
        assert key.columns == [column]
        assert key.duplicate_count == expected
        assert key.is_unique is False


@needs_demo_data
def test_null_counts_match_what_was_injected(demo_report, injected_defects) -> None:
    for target, expected in injected_defects["nulls_in_mandatory"].items():
        table, column = target.split(".")
        observed = demo_report.column(table, column)
        assert observed is not None
        assert observed.null_count == expected
        assert observed.observed_nullable is True


@needs_demo_data
def test_every_injected_defect_raises_a_finding(demo_report, injected_defects) -> None:
    errors = {f.target for f in demo_report.findings if f.severity is Severity.ERROR}
    expected = set(injected_defects["orphan_foreign_keys"]) | set(
        injected_defects["duplicate_primary_keys"]
    )
    assert expected <= errors


@needs_demo_data
def test_glossary_disagreement_is_reported(
    demo_report, credit_risk_glossary_columns, injected_defects
) -> None:
    """The nulled column is marked mandatory in the glossary; the data wins."""
    findings = profiler.reconcile_with_glossary(demo_report, credit_risk_glossary_columns)
    targets = {f.target for f in findings}
    assert set(injected_defects["nulls_in_mandatory"]) <= targets
    assert all(f.severity is Severity.WARNING for f in findings)


@needs_demo_data
def test_row_counts_cover_every_table(demo_report, credit_risk_pdm: PDM) -> None:
    assert set(demo_report.row_counts) == {e.name for e in credit_risk_pdm.entities}
    assert all(count > 0 for count in demo_report.row_counts.values())


# ---------------------------------------------------------------------------
# The asymmetry: profiling relaxes, never tightens
# ---------------------------------------------------------------------------


def test_observed_nulls_make_a_column_nullable(credit_risk_pdm: PDM) -> None:
    entity = credit_risk_pdm.entities[0]
    column = entity.columns[0]
    report = ProfileReport(
        source="test",
        row_counts={entity.name: 100},
        columns=[
            ColumnProfile(table=entity.name, column=column.name, row_count=100, null_count=4)
        ],
    )
    annotated = profiler.apply_profile(credit_risk_pdm, report)
    assert annotated.entity(entity.name).column(column.name).mode.value == "NULLABLE"


def test_no_observed_nulls_does_not_make_a_column_mandatory(credit_risk_pdm: PDM) -> None:
    """Absence of evidence is not evidence of a constraint."""
    entity = credit_risk_pdm.entities[0]
    column = entity.columns[0]
    before = column.mode.value
    report = ProfileReport(
        source="test",
        row_counts={entity.name: 100},
        columns=[
            ColumnProfile(table=entity.name, column=column.name, row_count=100, null_count=0)
        ],
    )
    annotated = profiler.apply_profile(credit_risk_pdm, report)
    assert annotated.entity(entity.name).column(column.name).mode.value == before


def test_a_one_to_one_snapshot_does_not_narrow_a_declared_relationship(
    credit_risk_pdm: PDM,
) -> None:
    """A snapshot that happens to be 1:1 is not a 1:1 constraint.

    The observation is worth reporting, but rewriting the model on it would
    make the diagram depend on which day the data was profiled.
    """
    rel = next(r for r in credit_risk_pdm.relationships if r.type.value == "one-to-many")
    report = ProfileReport(
        source="test",
        relationships=[
            RelationshipProfile(
                from_entity=rel.from_entity,
                from_column=rel.from_column,
                to_entity=rel.to_entity,
                to_column=rel.to_column,
                child_row_count=5_000,
                max_children_per_parent=1,
            )
        ],
    )
    annotated = profiler.apply_profile(credit_risk_pdm, report)
    observed = next(
        r
        for r in annotated.relationships
        if r.from_entity == rel.from_entity and r.from_column == rel.from_column
    )
    assert observed.type.value == "one-to-many"

    # It is still surfaced, as an observation rather than a change.
    findings = profiler.derive_findings(report, credit_risk_pdm)
    assert any(
        f.severity is Severity.INFO and f.target == f"{rel.from_entity}.{rel.from_column}"
        for f in findings
    )


def test_observed_fan_out_widens_a_one_to_one_relationship(credit_risk_pdm: PDM) -> None:
    """The other direction *is* proof: two children contradict a 1:1 model."""
    pdm = credit_risk_pdm.model_copy(deep=True)
    rel = pdm.relationships[0]
    rel.type = rel.type.__class__("one-to-one")

    report = ProfileReport(
        source="test",
        relationships=[
            RelationshipProfile(
                from_entity=rel.from_entity,
                from_column=rel.from_column,
                to_entity=rel.to_entity,
                to_column=rel.to_column,
                child_row_count=100,
                max_children_per_parent=7,
            )
        ],
    )
    annotated = profiler.apply_profile(pdm, report)
    assert annotated.relationships[0].type.value == "one-to-many"
    assert annotated.relationships[0].provenance is KeyProvenance.PROFILED
    assert any(f.severity is Severity.WARNING for f in profiler.derive_findings(report, pdm))


# ---------------------------------------------------------------------------
# Both implementations, one shape
# ---------------------------------------------------------------------------


class _FakeQueryResult:
    def __init__(self, row: dict) -> None:
        self._rows = [row]

    def result(self):
        return iter(self._rows)


class _CsvBackedBigQueryClient:
    """A BigQuery client double that answers the profiler's SQL from the CSVs.

    Rather than hand-writing expected aggregates — which would only prove the
    test agrees with itself — it computes them from the same files the CSV
    profiler reads. That makes the two implementations directly comparable on
    identical data. It understands only the four query shapes the profiler
    emits, and says so loudly if it meets a fifth.
    """

    _FULL_NAME = re.compile(r"`[\w-]+\.[\w-]+\.(\w+)`")

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._cache: dict[str, list[dict]] = {}

    def _rows(self, table: str) -> list[dict]:
        if table not in self._cache:
            with (self.directory / f"{table}.csv").open(encoding="utf-8") as handle:
                self._cache[table] = list(csv.DictReader(handle))
        return self._cache[table]

    def get_table(self, ref: str):
        table = str(ref).split(".")[-1]
        return type("T", (), {"num_bytes": (self.directory / f"{table}.csv").stat().st_size})()

    def query(self, sql: str) -> _FakeQueryResult:
        tables = self._FULL_NAME.findall(sql)

        if "max_children" in sql:
            column = re.search(r"WHERE `(\w+)` IS NOT NULL GROUP BY", sql).group(1)
            counts: dict[str, int] = {}
            for row in self._rows(tables[0]):
                if row[column]:
                    counts[row[column]] = counts.get(row[column], 0) + 1
            return _FakeQueryResult({"max_children": max(counts.values()) if counts else 0})

        if "child_rows" in sql:
            child, parent = tables[0], tables[1]
            from_column = re.search(r"COUNTIF\(c\.`(\w+)` IS NULL\)", sql).group(1)
            to_column = re.search(r"ON c\.`\w+` = p\.`(\w+)`", sql).group(1)
            parent_values = {r[to_column] for r in self._rows(parent) if r[to_column]}
            child_rows = self._rows(child)
            return _FakeQueryResult(
                {
                    "child_rows": len(child_rows),
                    "null_count": sum(1 for r in child_rows if not r[from_column]),
                    "orphans": sum(
                        1
                        for r in child_rows
                        if r[from_column] and r[from_column] not in parent_values
                    ),
                }
            )

        if "TO_JSON_STRING" in sql:
            keys = re.findall(r"`(\w+)`", re.search(r"STRUCT\((.*?)\)", sql).group(1))
            rows = [r for r in self._rows(tables[0]) if all(r[k] for k in keys)]
            return _FakeQueryResult(
                {"n": len(rows), "d": len({tuple(r[k] for k in keys) for r in rows})}
            )

        if "row_count" in sql:
            rows = self._rows(tables[0])
            answer: dict[str, int] = {"row_count": len(rows)}
            for column, index in re.findall(r"COUNTIF\(`(\w+)` IS NULL\) AS null_(\d+)", sql):
                answer[f"null_{index}"] = sum(1 for r in rows if not r.get(column))
            for column, index in re.findall(
                r"COUNT\(DISTINCT `(\w+)`\) AS distinct_(\d+)", sql
            ):
                answer[f"distinct_{index}"] = len({r[column] for r in rows if r.get(column)})
            return _FakeQueryResult(answer)

        raise AssertionError(f"The double does not know this query shape:\n{sql}")


@needs_demo_data
def test_csv_profiler_rejects_a_directory_with_no_matching_csvs(
    tmp_path: Path, credit_risk_pdm: PDM
) -> None:
    (tmp_path / "unrelated.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ProfilingUnavailable):
        CsvProfiler(tmp_path).profile(credit_risk_pdm)


def test_csv_profiler_rejects_a_path_that_is_not_a_directory(tmp_path: Path) -> None:
    path = tmp_path / "not_a_dir.csv"
    path.write_text("a\n1\n", encoding="utf-8")
    with pytest.raises(ProfilingUnavailable):
        CsvProfiler(path)


@needs_demo_data
def test_sample_size_caps_the_rows_read(credit_risk_pdm: PDM) -> None:
    report = CsvProfiler(DEMO_DIR).profile(credit_risk_pdm, sample_size=50)
    assert all(count <= 50 for count in report.row_counts.values())


@needs_demo_data
def test_csv_estimate_reports_no_query_cost(credit_risk_pdm: PDM) -> None:
    estimate = CsvProfiler(DEMO_DIR).estimate(credit_risk_pdm)
    assert estimate.query_count == 0
    # None, not zero: local files have no billable figure to report at all.
    assert estimate.estimated_bytes_scanned is None
    assert estimate.table_count == len(credit_risk_pdm.entities)


@needs_demo_data
def test_bigquery_estimate_scales_with_table_size(credit_risk_pdm: PDM) -> None:
    from services.profiler import BigQueryProfiler

    client = _CsvBackedBigQueryClient(DEMO_DIR)
    estimate = BigQueryProfiler(client, "p", "d").estimate(credit_risk_pdm)
    assert estimate.estimated_bytes_scanned > 0
    assert estimate.query_count >= len(credit_risk_pdm.entities)
    assert "Upper bound" in estimate.note


@needs_demo_data
def test_both_profilers_agree_on_the_same_data(
    credit_risk_pdm: PDM, demo_report: ProfileReport
) -> None:
    """One protocol, two implementations, and they must not disagree.

    Two separate code paths compute these numbers — pandas in one, SQL against
    a double in the other. If they ever diverge, one of them is wrong, and the
    warehouse path is the one nobody can check by eye.
    """
    from services.profiler import BigQueryProfiler

    warehouse = BigQueryProfiler(_CsvBackedBigQueryClient(DEMO_DIR), "p", "d").profile(
        credit_risk_pdm
    )

    assert warehouse.row_counts == demo_report.row_counts

    for observed in demo_report.columns:
        counterpart = warehouse.column(observed.table, observed.column)
        assert counterpart is not None, f"{observed.table}.{observed.column} unprofiled"
        assert counterpart.null_count == observed.null_count
        assert counterpart.distinct_count == observed.distinct_count

    for observed in demo_report.relationships:
        counterpart = warehouse.relationship(observed.from_entity, observed.from_column)
        assert counterpart is not None
        assert counterpart.orphan_count == observed.orphan_count
        assert counterpart.child_row_count == observed.child_row_count
        assert counterpart.max_children_per_parent == observed.max_children_per_parent

    csv_keys = {(k.table, tuple(k.columns)): k.duplicate_count for k in demo_report.keys}
    bq_keys = {(k.table, tuple(k.columns)): k.duplicate_count for k in warehouse.keys}
    assert bq_keys == csv_keys

    assert [(f.severity, f.target) for f in warehouse.findings] == [
        (f.severity, f.target) for f in demo_report.findings
    ]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@needs_demo_data
def test_profile_endpoint_runs_and_persists(ddl_session_client, injected_defects) -> None:
    client, headers = ddl_session_client

    assert client.get("/api/profile", headers=headers).status_code == 404

    response = client.post("/api/profile/run", headers=headers, json={"csv_directory": "demo"})
    assert response.status_code == 200, response.text
    report = ProfileReport.model_validate(response.json())
    assert sum(report.row_counts.values()) > 0

    errors = {f.target for f in report.findings if f.severity is Severity.ERROR}
    assert set(injected_defects["orphan_foreign_keys"]) <= errors

    # The disagreement with the glossary is only visible through the endpoint,
    # which is where the glossary and the data meet.
    warnings = {f.target for f in report.findings if f.severity is Severity.WARNING}
    assert set(injected_defects["nulls_in_mandatory"]) <= warnings

    stored = client.get("/api/profile", headers=headers)
    assert stored.status_code == 200
    assert stored.json()["row_counts"] == report.row_counts


@needs_demo_data
def test_profile_run_annotates_the_stored_pdm(ddl_session_client) -> None:
    client, headers = ddl_session_client
    before = client.get("/api/pdm", headers=headers).json()
    assert all(e["row_count"] is None for e in before["entities"])

    client.post("/api/profile/run", headers=headers, json={"csv_directory": "demo"})

    after = client.get("/api/pdm", headers=headers).json()
    assert any(e["row_count"] for e in after["entities"])


@needs_demo_data
def test_profile_run_can_leave_the_pdm_alone(ddl_session_client) -> None:
    client, headers = ddl_session_client
    client.post(
        "/api/profile/run",
        headers=headers,
        json={"csv_directory": "demo", "apply_to_pdm": False},
    )
    after = client.get("/api/pdm", headers=headers).json()
    assert all(e["row_count"] is None for e in after["entities"])


def test_profile_rejects_a_directory_outside_the_data_root(ddl_session_client) -> None:
    """The request names a path, so it must not become a file-read primitive."""
    client, headers = ddl_session_client
    response = client.post(
        "/api/profile/run", headers=headers, json={"csv_directory": "../../etc"}
    )
    assert response.status_code == 400
    assert "inside" in response.json()["detail"]


def test_profile_before_a_pdm_is_a_404(ddl_session_empty) -> None:
    client, headers = ddl_session_empty
    response = client.post("/api/profile/run", headers=headers, json={})
    assert response.status_code == 404
    assert "PDM" in response.json()["detail"]


@needs_demo_data
def test_estimate_endpoint_does_not_run_the_profile(ddl_session_client) -> None:
    client, headers = ddl_session_client
    response = client.post(
        "/api/profile/estimate", headers=headers, json={"csv_directory": "demo"}
    )
    assert response.status_code == 200
    assert response.json()["query_count"] == 0
    assert client.get("/api/profile", headers=headers).status_code == 404
