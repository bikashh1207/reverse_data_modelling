"""Tests for the deterministic PDM inference layer."""

from __future__ import annotations

import pytest
from google.cloud import bigquery

from services.inference import (
    DeclaredConstraints,
    RawColumn,
    RawTable,
    detect_junction,
    entity_key,
    flatten_schema_fields,
    infer_foreign_keys,
    infer_primary_keys,
    is_audit_column,
    singularize,
    strip_key_suffix,
    strip_table_prefix,
    types_compatible,
)


# ---------------------------------------------------------------------------
# Naming utilities
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("users", "user"),
        ("orders", "order"),
        ("categories", "category"),
        ("boxes", "box"),
        ("branches", "branch"),
        ("addresses", "address"),
        ("people", "person"),
        # Words ending in 's' that are not plurals must survive intact, or we
        # invent phantom foreign keys pointing at tables like `statu`.
        ("status", "status"),
        ("analysis", "analysis"),
        ("bonus", "bonus"),
        ("alias", "alias"),
        ("user", "user"),
    ],
)
def test_singularize(word: str, expected: str) -> None:
    assert singularize(word) == expected


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        ("dim_customers", "customers"),
        ("fact_sales", "sales"),
        ("stg_orders", "orders"),
        ("orders", "orders"),
        ("t_events", "events"),
    ],
)
def test_strip_table_prefix(table: str, expected: str) -> None:
    assert strip_table_prefix(table) == expected


def test_entity_key_combines_prefix_and_plural_handling() -> None:
    assert entity_key("dim_customers") == "customer"
    assert entity_key("fact_order_items") == "order_item"


@pytest.mark.parametrize(
    ("column", "expected"),
    [
        ("customer_id", "customer"),
        ("product_key", "product"),
        ("user_sk", "user"),
        ("id", None),  # no stem left over
        ("name", None),
        ("code", None),  # shorter than the '_code' suffix
    ],
)
def test_strip_key_suffix(column: str, expected: str | None) -> None:
    assert strip_key_suffix(column) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("created_at", True),
        ("updated_at", True),
        ("_loaded_at", True),
        ("dbt_updated_at", True),
        ("is_deleted", True),
        ("sale_price", False),
        ("status", False),
    ],
)
def test_is_audit_column(name: str, expected: bool) -> None:
    assert is_audit_column(name) is expected


def test_types_compatible_groups_by_family() -> None:
    assert types_compatible("INT64", "INTEGER")
    assert types_compatible("NUMERIC", "FLOAT64")
    assert types_compatible("DATE", "TIMESTAMP")
    assert not types_compatible("INT64", "STRING")
    assert not types_compatible("STRING", "BOOL")


# ---------------------------------------------------------------------------
# Primary keys
# ---------------------------------------------------------------------------


def _table(name: str, columns: list[tuple[str, str, str]]) -> RawTable:
    return RawTable(
        name=name,
        dataset="d",
        columns=[RawColumn(name=n, data_type=t, mode=m) for n, t, m in columns],
    )


def test_declared_primary_key_beats_heuristic(no_constraints: DeclaredConstraints) -> None:
    table = _table("orders", [("id", "INT64", "REQUIRED"), ("order_ref", "STRING", "REQUIRED")])
    declared = DeclaredConstraints(primary_keys={"orders": ["order_ref"]})

    heuristic = infer_primary_keys(table, no_constraints)
    assert [k.column for k in heuristic] == ["id"]
    assert heuristic[0].provenance == "heuristic"

    from_declaration = infer_primary_keys(table, declared)
    assert [k.column for k in from_declaration] == ["order_ref"]
    assert from_declaration[0].provenance == "declared"


def test_declared_composite_primary_key_is_preserved() -> None:
    table = _table(
        "order_lines",
        [("order_id", "INT64", "REQUIRED"), ("line_no", "INT64", "REQUIRED"), ("qty", "INT64", "NULLABLE")],
    )
    declared = DeclaredConstraints(primary_keys={"order_lines": ["order_id", "line_no"]})
    keys = infer_primary_keys(table, declared)
    assert [k.column for k in keys] == ["order_id", "line_no"]


def test_primary_key_candidate_priority(no_constraints: DeclaredConstraints) -> None:
    """`id` outranks `<entity>_id` when a table carries both."""
    table = _table("orders", [("order_id", "INT64", "REQUIRED"), ("id", "INT64", "REQUIRED")])
    assert [k.column for k in infer_primary_keys(table, no_constraints)] == ["id"]


def test_primary_key_falls_back_to_entity_named_column(
    no_constraints: DeclaredConstraints,
) -> None:
    table = _table("orders", [("order_id", "INT64", "REQUIRED"), ("status", "STRING", "NULLABLE")])
    assert [k.column for k in infer_primary_keys(table, no_constraints)] == ["order_id"]


def test_ambiguous_primary_key_is_declined(no_constraints: DeclaredConstraints) -> None:
    """Two equally plausible candidates means we return nothing.

    Guessing wrong here would misdirect every relationship that points at this
    table, so an absent key is the safer answer than a coin flip.
    """
    table = _table(
        "product_tags",
        [("product_id", "INT64", "REQUIRED"), ("tag_id", "INT64", "REQUIRED")],
    )
    assert infer_primary_keys(table, no_constraints) == []


def test_repeated_column_is_never_a_primary_key(no_constraints: DeclaredConstraints) -> None:
    table = _table("events", [("id", "INT64", "REPEATED"), ("name", "STRING", "NULLABLE")])
    assert infer_primary_keys(table, no_constraints) == []


# ---------------------------------------------------------------------------
# Foreign keys, against the recorded fixture
# ---------------------------------------------------------------------------


@pytest.fixture
def inferred(raw_tables: list[RawTable], no_constraints: DeclaredConstraints):
    pks = {t.name: infer_primary_keys(t, no_constraints) for t in raw_tables}
    fks = infer_foreign_keys(raw_tables, pks, no_constraints)
    return raw_tables, pks, fks


def _fk(fks, from_table: str, from_column: str):
    return next(
        (f for f in fks if f.from_table == from_table and f.from_column == from_column), None
    )


def test_fixture_primary_keys(inferred) -> None:
    _, pks, _ = inferred
    assert [k.column for k in pks["users"]] == ["id"]
    assert [k.column for k in pks["orders"]] == ["order_id"]
    assert [k.column for k in pks["order_items"]] == ["id"]
    assert [k.column for k in pks["user_profiles"]] == ["user_id"]
    # A pure bridge table has two equally good candidates, so none is chosen.
    assert pks["product_tags"] == []
    # `shipment_status` ends in 's' but is singular, and has no key-shaped
    # column at all — correctly left without a primary key.
    assert pks["shipment_status"] == []


def test_plural_column_to_table_resolution(inferred) -> None:
    """`orders.user_id` resolves to the `users` table despite the plural."""
    _, _, fks = inferred
    fk = _fk(fks, "orders", "user_id")
    assert fk is not None
    assert (fk.to_table, fk.to_column) == ("users", "id")
    assert fk.relationship == "one-to-many"
    assert fk.provenance == "heuristic"


def test_surrogate_key_is_not_a_self_reference(inferred) -> None:
    """`orders.order_id` is the table's own PK, not an FK back to itself."""
    _, _, fks = inferred
    assert _fk(fks, "orders", "order_id") is None


def test_genuine_self_reference_is_detected(inferred) -> None:
    """`employees.employee_id` is not the PK, so it *is* a real self-reference."""
    _, _, fks = inferred
    fk = _fk(fks, "employees", "employee_id")
    assert fk is not None
    assert (fk.to_table, fk.to_column) == ("employees", "id")


def test_pk_that_is_also_an_fk_yields_one_to_one(inferred) -> None:
    _, _, fks = inferred
    fk = _fk(fks, "user_profiles", "user_id")
    assert fk is not None
    assert fk.relationship == "one-to-one"


def test_denormalized_column_does_not_invent_a_relationship(inferred) -> None:
    """`inventory_items.product_distribution_center_id` names no real table.

    It is a flattened copy of a product attribute. Matching it to
    `distribution_centers` on a suffix would be a plausible-looking mistake.
    """
    _, _, fks = inferred
    assert _fk(fks, "inventory_items", "product_distribution_center_id") is None
    # ...while the genuine reference on `products` is found.
    assert _fk(fks, "products", "distribution_center_id") is not None


def test_type_mismatch_blocks_a_foreign_key() -> None:
    tables = [
        _table("orders", [("order_id", "INT64", "REQUIRED"), ("user_id", "STRING", "NULLABLE")]),
        _table("users", [("id", "INT64", "REQUIRED")]),
    ]
    declared = DeclaredConstraints()
    pks = {t.name: infer_primary_keys(t, declared) for t in tables}
    fks = infer_foreign_keys(tables, pks, declared)
    assert _fk(fks, "orders", "user_id") is None


def test_declared_foreign_key_is_marked_as_declared() -> None:
    tables = [
        _table("orders", [("order_id", "INT64", "REQUIRED"), ("buyer", "INT64", "NULLABLE")]),
        _table("users", [("id", "INT64", "REQUIRED")]),
    ]
    declared = DeclaredConstraints(
        foreign_keys=[
            {"from_table": "orders", "from_column": "buyer", "to_table": "users", "to_column": "id"}
        ]
    )
    pks = {t.name: infer_primary_keys(t, declared) for t in tables}
    fks = infer_foreign_keys(tables, pks, declared)
    fk = _fk(fks, "orders", "buyer")
    assert fk is not None
    assert fk.provenance == "declared"
    # A column named `buyer` carries no naming signal; only the declaration found it.


def test_declared_foreign_key_to_an_unselected_table_is_ignored() -> None:
    tables = [_table("orders", [("order_id", "INT64", "REQUIRED")])]
    declared = DeclaredConstraints(
        foreign_keys=[
            {
                "from_table": "orders",
                "from_column": "order_id",
                "to_table": "not_selected",
                "to_column": "id",
            }
        ]
    )
    pks = {t.name: infer_primary_keys(t, declared) for t in tables}
    assert infer_foreign_keys(tables, pks, declared) == []


# ---------------------------------------------------------------------------
# Junction detection
# ---------------------------------------------------------------------------


def test_pure_bridge_table_is_flagged(inferred) -> None:
    tables, pks, fks = inferred
    product_tags = next(t for t in tables if t.name == "product_tags")
    assert detect_junction(product_tags, pks, fks) is True


def test_associative_entity_with_attributes_is_not_a_bridge(inferred) -> None:
    """`order_items` has four FKs but also carries `sale_price` and `status`.

    Collapsing it to a bare many-to-many edge would discard real business data,
    so it stays a first-class entity.
    """
    tables, pks, fks = inferred
    order_items = next(t for t in tables if t.name == "order_items")
    assert detect_junction(order_items, pks, fks) is False


def test_single_fk_table_is_not_a_bridge(inferred) -> None:
    tables, pks, fks = inferred
    user_profiles = next(t for t in tables if t.name == "user_profiles")
    assert detect_junction(user_profiles, pks, fks) is False


# ---------------------------------------------------------------------------
# Nested schema flattening
# ---------------------------------------------------------------------------


def test_flatten_nested_records_into_dotted_paths() -> None:
    schema = [
        bigquery.SchemaField("id", "INT64", mode="REQUIRED"),
        bigquery.SchemaField(
            "address",
            "RECORD",
            mode="NULLABLE",
            fields=(
                bigquery.SchemaField("city", "STRING"),
                bigquery.SchemaField(
                    "geo",
                    "RECORD",
                    fields=(bigquery.SchemaField("lat", "FLOAT64"),),
                ),
            ),
        ),
        bigquery.SchemaField("tags", "STRING", mode="REPEATED"),
    ]

    columns = flatten_schema_fields(schema)
    names = [c.name for c in columns]

    # The RECORD container is kept alongside its leaves so the nesting stays
    # visible in the model rather than being silently flattened away.
    assert names == ["id", "address", "address.city", "address.geo", "address.geo.lat", "tags"]
    assert next(c for c in columns if c.name == "tags").mode == "REPEATED"
    assert next(c for c in columns if c.name == "address.geo.lat").data_type == "FLOAT64"
