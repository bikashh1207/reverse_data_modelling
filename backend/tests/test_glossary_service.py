"""Tests for glossary ingestion, shape detection, and rollup."""

from __future__ import annotations

import json

import pytest

from models.schemas import GlossaryColumnEntry
from services import glossary_service
from services.glossary_service import GlossaryParseError

COLUMN_CSV = b"""table_name,physical_column,data_type,is_nullable,business_entity,business_term,regulatory_tag,confidence,source_of_definition,definition,open_question
customer,customer_id,STRING,NO,Customer,Customer Identifier,AnaCredit,High,DDL description,Unique identifier for a customer.,
customer,,,,Customer,Customer,Party,High,Curated definition,A borrowing party.,
orders,order_id,STRING,NO,Order,Order Identifier,,High,Naming,Unique order identifier.,Confirm surrogate vs natural key.
"""

TERM_CSV = b"""term,definition,synonyms,domain,source_tables
Customer,"A borrowing party, retail or corporate.","Client; Counterparty",Party,customer
Order,An instruction to buy.,Purchase,Sales,orders
"""


# ---------------------------------------------------------------------------
# Shape detection
# ---------------------------------------------------------------------------


def test_column_shape_is_detected() -> None:
    shape, columns, terms, warnings = glossary_service.ingest(COLUMN_CSV, "g.csv")
    assert shape == "column"
    assert len(columns) == 3
    assert warnings == []


def test_term_shape_is_detected() -> None:
    shape, columns, terms, _ = glossary_service.ingest(TERM_CSV, "g.csv")
    assert shape == "term"
    assert columns == []
    assert {t.term for t in terms} == {"Customer", "Order"}


def test_physical_column_header_is_decisive() -> None:
    """No term-level glossary has a `physical_column`, so one hit is enough."""
    rows = [{"physical_column": "id", "anything_else": "x"}]
    assert glossary_service.detect_shape(rows) == "column"


def test_unrecognisable_headers_raise_with_the_headers_listed() -> None:
    with pytest.raises(GlossaryParseError, match="foo"):
        glossary_service.detect_shape([{"foo": 1, "bar": 2}])


# ---------------------------------------------------------------------------
# Formats
# ---------------------------------------------------------------------------


def test_json_array_is_accepted() -> None:
    payload = json.dumps(
        [{"term": "Customer", "definition": "A party.", "domain": "Party"}]
    ).encode()
    shape, _, terms, _ = glossary_service.ingest(payload, "g.json")
    assert shape == "term"
    assert terms[0].term == "Customer"


def test_json_object_with_a_terms_key_is_unwrapped() -> None:
    payload = json.dumps({"terms": [{"term": "Customer", "domain": "Party"}]}).encode()
    _, _, terms, _ = glossary_service.ingest(payload, "g.json")
    assert terms[0].term == "Customer"


def test_semicolon_delimited_csv_is_handled() -> None:
    content = b"term;definition;domain\nCustomer;A party.;Party\n"
    _, _, terms, _ = glossary_service.ingest(content, "g.csv")
    assert terms[0].term == "Customer"


def test_utf8_bom_is_stripped() -> None:
    """Excel writes a BOM, which would otherwise corrupt the first header."""
    content = "﻿term,definition,domain\nCustomer,A party.,Party\n".encode("utf-8")
    _, _, terms, _ = glossary_service.ingest(content, "g.csv")
    assert terms[0].term == "Customer"


def test_empty_upload_raises() -> None:
    with pytest.raises(GlossaryParseError):
        glossary_service.ingest(b"", "g.csv")


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------


def test_header_aliases_are_resolved_without_a_mapping() -> None:
    content = b"Table,Column,Type,Entity,Business Name,Description\ncustomer,id,STRING,Customer,Customer Id,The id.\n"
    shape, columns, _, _ = glossary_service.ingest(content, "g.csv")
    assert shape == "column"
    assert columns[0].table_name == "customer"
    assert columns[0].physical_column == "id"
    assert columns[0].business_term == "Customer Id"


def test_explicit_column_mapping_wins() -> None:
    content = b"tbl,col,meaning\ncustomer,id,The identifier.\n"
    shape, columns, _, _ = glossary_service.ingest(
        content,
        "g.csv",
        mapping={"table_name": "tbl", "physical_column": "col", "definition": "meaning"},
    )
    assert columns[0].table_name == "customer"
    assert columns[0].definition == "The identifier."


def test_delimited_synonyms_are_split() -> None:
    """Spreadsheets routinely put several synonyms in one cell."""
    _, _, terms, _ = glossary_service.ingest(TERM_CSV, "g.csv")
    customer = next(t for t in terms if t.term == "Customer")
    assert customer.synonyms == ["Client", "Counterparty"]


def test_duplicate_rows_keep_the_last_and_warn() -> None:
    content = (
        b"term,definition\nCustomer,First definition.\nCustomer,Second definition.\n"
    )
    _, _, terms, warnings = glossary_service.ingest(content, "g.csv")
    assert len(terms) == 1
    assert terms[0].definition == "Second definition."
    assert any("duplicate" in w.lower() for w in warnings)


def test_row_without_a_table_name_is_skipped_with_a_warning() -> None:
    content = b"table_name,physical_column,definition\n,id,orphan row\ncustomer,id,real row\n"
    _, columns, _, warnings = glossary_service.ingest(content, "g.csv")
    assert len(columns) == 1
    assert any("no table name" in w.lower() for w in warnings)


# ---------------------------------------------------------------------------
# Nullability
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("NO", False), ("no", False), ("N", False), ("FALSE", False), ("0", False),
        ("REQUIRED", False),
        ("YES", True), ("yes", True), ("Y", True), ("TRUE", True),
        # Silence must not be read as "mandatory": rendering an optional
        # relationship as required is the more misleading of the two errors.
        ("", True),
    ],
)
def test_nullable_interpretation(value: str, expected: bool) -> None:
    entry = GlossaryColumnEntry(table_name="t", physical_column="c", is_nullable=value)
    assert entry.nullable is expected


# ---------------------------------------------------------------------------
# Rollup
# ---------------------------------------------------------------------------


def test_rollup_prefers_the_entity_row_definition() -> None:
    """The entity's definition must not be borrowed from one of its columns."""
    _, columns, terms, _ = glossary_service.ingest(COLUMN_CSV, "g.csv")
    customer = next(t for t in terms if t.term == "Customer")
    assert customer.definition == "A borrowing party."
    assert customer.domain == "Party"
    assert customer.source_tables == ["customer"]


def test_rollup_falls_back_when_there_is_no_entity_row() -> None:
    entries = [
        GlossaryColumnEntry(
            table_name="orders", physical_column="id", business_entity="Order", definition="x"
        )
    ]
    terms = glossary_service.rollup_to_terms(entries)
    assert terms[0].term == "Order"
    assert terms[0].definition == ""  # honest: no entity-level definition was given
    assert terms[0].source_tables == ["orders"]


def test_rollup_groups_multiple_tables_under_one_entity() -> None:
    entries = [
        GlossaryColumnEntry(table_name="collateral", physical_column="id", business_entity="Collateral"),
        GlossaryColumnEntry(
            table_name="collateral_allocation", physical_column="id", business_entity="Collateral"
        ),
    ]
    terms = glossary_service.rollup_to_terms(entries)
    assert len(terms) == 1
    assert terms[0].source_tables == ["collateral", "collateral_allocation"]
    assert "collateral_allocation" in terms[0].synonyms


def test_index_by_column_excludes_entity_rows() -> None:
    _, columns, _, _ = glossary_service.ingest(COLUMN_CSV, "g.csv")
    index = glossary_service.index_by_column(columns)
    assert ("customer", "customer_id") in index
    assert ("customer", "") not in index
