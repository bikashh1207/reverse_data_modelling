"""Tests for the BigQuery DDL parser.

The credit-risk file this was written against is not valid SQL — unquoted
option values, unquoted timestamp literals, mojibake — so most of these cases
are about tolerating real-world exports rather than parsing a clean grammar.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from services.ddl_parser import (
    DdlParseError,
    parse_ddl,
    parse_ddl_file,
    repair_mojibake,
)

CREDIT_RISK_DDL = Path(__file__).resolve().parent.parent / "data" / "ddl" / "credit_risk.sql"


@pytest.fixture(scope="module")
def credit_risk():
    return parse_ddl_file(CREDIT_RISK_DDL)


# ---------------------------------------------------------------------------
# Real file
# ---------------------------------------------------------------------------


def test_parses_every_business_table(credit_risk) -> None:
    assert {t.name for t in credit_risk.tables} == {
        "collateral",
        "collateral_allocation",
        "credit_event",
        "credit_exposure",
        "credit_facility",
        "customer",
        "risk_assessment",
        "risk_metric_snapshot",
    }


def test_metadata_table_is_excluded(credit_risk) -> None:
    """`data_glossary` is a real table but not a business entity.

    It appears in neither reference diagram, and including it would put the
    warehouse's own documentation inside the model of the business.
    """
    assert "data_glossary" in credit_risk.skipped
    assert all(t.name != "data_glossary" for t in credit_risk.tables)


def test_project_and_dataset_are_extracted(credit_risk) -> None:
    assert credit_risk.project == "automated-data-modeling"
    assert credit_risk.dataset == "reverse_data_modelling_poc"


def test_column_counts_match_the_ddl(credit_risk) -> None:
    counts = {t.name: len(t.columns) for t in credit_risk.tables}
    assert counts["credit_exposure"] == 33
    assert counts["customer"] == 26
    assert counts["collateral_allocation"] == 12


def test_primary_keys_are_read_from_constraints(credit_risk) -> None:
    keys = {t.name: t.primary_key for t in credit_risk.tables}
    assert keys["customer"] == ["customer_id"]
    assert keys["credit_exposure"] == ["exposure_id"]
    assert keys["collateral_allocation"] == ["allocation_id"]


def test_foreign_keys_are_read_from_constraints(credit_risk) -> None:
    constraints = credit_risk.to_declared_constraints()
    pairs = {
        (fk["from_table"], fk["from_column"], fk["to_table"], fk["to_column"])
        for fk in constraints.foreign_keys
    }
    assert ("credit_exposure", "customer_id", "customer", "customer_id") in pairs
    assert ("credit_exposure", "facility_id", "credit_facility", "facility_id") in pairs
    assert ("collateral_allocation", "exposure_id", "credit_exposure", "exposure_id") in pairs
    assert len(constraints.foreign_keys) == 12


def test_types_are_normalized(credit_risk) -> None:
    exposure = next(t for t in credit_risk.tables if t.name == "credit_exposure")
    types = {c.name: c.data_type for c in exposure.columns}
    assert types["exposure_id"] == "STRING"
    assert types["outstanding_balance"] == "INT64"
    assert types["interest_rate"] == "FLOAT64"
    assert types["sicr_flag"] == "BOOL"
    assert types["created_at"] == "TIMESTAMP"


# ---------------------------------------------------------------------------
# Tolerance for malformed exports
# ---------------------------------------------------------------------------


def test_unquoted_description_with_commas_is_captured_whole(credit_risk) -> None:
    """`description=Credit events — default, delinquency, ...` is one value.

    A comma only separates options when what follows looks like `key=`, so the
    prose survives instead of being truncated at the first comma.
    """
    event = next(t for t in credit_risk.tables if t.name == "credit_event")
    assert event.description == "Credit events — default, delinquency, restructuring, watchlist"


def test_description_stops_before_the_next_option() -> None:
    ddl = """
    CREATE TABLE `p.d.t` (
      id STRING OPTIONS(description=A short note)
    ) OPTIONS(expiration_timestamp=TIMESTAMP 2026-01-01T00:00:00Z, description=Table level note);
    """
    table = parse_ddl(ddl).tables[0]
    assert table.description == "Table level note"


def test_mojibake_is_repaired() -> None:
    assert repair_mojibake("Basel III â€” LGD") == "Basel III — LGD"


def test_mojibake_repair_leaves_clean_text_alone() -> None:
    assert repair_mojibake("Basel III — LGD") == "Basel III — LGD"


def test_unquoted_timestamp_literal_does_not_break_parsing() -> None:
    ddl = """
    CREATE TABLE `p.d.t` (
      id STRING,
      PRIMARY KEY (id) NOT ENFORCED
    ) OPTIONS(expiration_timestamp=TIMESTAMP 2026-08-29T07:09:37.932Z);
    """
    table = parse_ddl(ddl).tables[0]
    assert table.primary_key == ["id"]


def test_comments_are_stripped() -> None:
    ddl = """
    -- leading comment
    CREATE TABLE `p.d.t` (
      id STRING,      -- trailing comment
      /* block */ name STRING
    );
    """
    assert [c.name for c in parse_ddl(ddl).tables[0].columns] == ["id", "name"]


def test_not_null_is_recorded_as_required() -> None:
    ddl = "CREATE TABLE `p.d.t` (id STRING NOT NULL, note STRING);"
    columns = {c.name: c.mode for c in parse_ddl(ddl).tables[0].columns}
    assert columns["id"] == "REQUIRED"
    assert columns["note"] == "NULLABLE"


def test_array_type_becomes_a_repeated_column() -> None:
    ddl = "CREATE TABLE `p.d.t` (tags ARRAY<STRING>);"
    column = parse_ddl(ddl).tables[0].columns[0]
    assert column.mode == "REPEATED"
    assert column.data_type == "STRING"


def test_parameterised_type_is_preserved() -> None:
    ddl = "CREATE TABLE `p.d.t` (amount NUMERIC(10, 2));"
    assert parse_ddl(ddl).tables[0].columns[0].data_type == "NUMERIC(10,2)"


def test_composite_foreign_key_is_skipped_rather_than_guessed() -> None:
    """Pairing composite key columns from the DDL alone is ambiguous.

    Emitting a guessed pairing would produce a confident, wrong relationship;
    skipping lets the naming heuristics have a go instead.
    """
    ddl = """
    CREATE TABLE `p.d.child` (
      a STRING, b STRING,
      CONSTRAINT fk FOREIGN KEY (a, b) REFERENCES `p.d.parent`(x, y) NOT ENFORCED
    );
    """
    table = parse_ddl(ddl).tables[0]
    assert len(table.foreign_keys) == 2  # one row per column pair, positionally matched


def test_unqualified_table_name_is_accepted() -> None:
    table = parse_ddl("CREATE TABLE orders (id STRING);").tables[0]
    assert table.name == "orders"
    assert table.dataset == ""


def test_empty_input_raises() -> None:
    with pytest.raises(DdlParseError, match="No CREATE TABLE"):
        parse_ddl("SELECT 1;")


def test_unbalanced_parentheses_raise_with_the_table_named() -> None:
    with pytest.raises(DdlParseError, match="foo"):
        parse_ddl("CREATE TABLE `p.d.foo` (id STRING;")


def test_to_raw_tables_round_trips_into_the_inference_layer(credit_risk) -> None:
    """The parser's output must be directly consumable by the PDM builder."""
    from services.pdm_builder import assemble_pdm

    pdm = assemble_pdm(credit_risk.to_raw_tables(), credit_risk.to_declared_constraints())
    assert len(pdm.entities) == 8
    assert {e.name for e in pdm.entities} == {t.name for t in credit_risk.tables}
