"""Tests for PDM assembly — the step that turns inference output into the
agreed wire format."""

from __future__ import annotations

import json

from models.schemas import PDM, KeyProvenance, RelationshipType
from services.inference import DeclaredConstraints, RawTable
from services.pdm_builder import assemble_pdm


def test_wire_format_uses_schema_alias(raw_tables: list[RawTable]) -> None:
    """The dataset field must serialize as `schema`, not `schema_name`.

    `schema` shadows a BaseModel attribute, so it is declared under a safe
    Python name with an alias. If `by_alias` ever stops defaulting to True the
    published contract silently changes, which is what this guards.
    """
    pdm = assemble_pdm(raw_tables, project_id="p", dataset_id="thelook_ecommerce")
    payload = pdm.model_dump(mode="json")

    entity = payload["entities"][0]
    assert "schema" in entity
    assert "schema_name" not in entity
    assert entity["schema"] == "thelook_ecommerce"

    # And it round-trips back through validation.
    assert PDM.model_validate(json.loads(pdm.model_dump_json())).entities[0].schema_name == (
        "thelook_ecommerce"
    )


def test_model_type_is_pinned(raw_tables: list[RawTable]) -> None:
    assert assemble_pdm(raw_tables).model_type == "PDM"


def test_columns_carry_key_flags_and_references(raw_tables: list[RawTable]) -> None:
    pdm = assemble_pdm(raw_tables)
    orders = pdm.entity("orders")
    assert orders is not None

    order_id = orders.column("order_id")
    assert order_id is not None and order_id.is_primary_key and not order_id.is_foreign_key

    user_id = orders.column("user_id")
    assert user_id is not None
    assert user_id.is_foreign_key
    assert user_id.references is not None
    assert (user_id.references.table, user_id.references.column) == ("users", "id")

    status = orders.column("status")
    assert status is not None
    assert not status.is_primary_key and not status.is_foreign_key
    assert status.key_provenance is None


def test_partitioning_and_clustering_are_preserved(raw_tables: list[RawTable]) -> None:
    orders = assemble_pdm(raw_tables).entity("orders")
    assert orders is not None
    assert orders.partition_column == "created_at"
    assert orders.clustering_fields == ["user_id"]
    assert orders.row_count == 125226


def test_provenance_is_reported_per_column(raw_tables: list[RawTable]) -> None:
    declared = DeclaredConstraints(primary_keys={"users": ["id"]})
    pdm = assemble_pdm(raw_tables, declared)

    users_id = pdm.entity("users").column("id")
    assert users_id.key_provenance is KeyProvenance.DECLARED

    # Nothing was declared for `orders`, so its key stays marked as a guess.
    orders_pk = pdm.entity("orders").column("order_id")
    assert orders_pk.key_provenance is KeyProvenance.HEURISTIC


def test_column_that_is_both_pk_and_fk_reports_the_weaker_provenance(
    raw_tables: list[RawTable],
) -> None:
    """`user_profiles.user_id` is a declared PK but only an inferred FK.

    Reporting it as `declared` would overstate how much we actually know.
    """
    declared = DeclaredConstraints(primary_keys={"user_profiles": ["user_id"]})
    column = assemble_pdm(raw_tables, declared).entity("user_profiles").column("user_id")

    assert column.is_primary_key and column.is_foreign_key
    assert column.key_provenance is KeyProvenance.HEURISTIC


def test_bridge_table_yields_a_many_to_many_relationship(raw_tables: list[RawTable]) -> None:
    pdm = assemble_pdm(raw_tables)

    product_tags = pdm.entity("product_tags")
    assert product_tags is not None and product_tags.is_junction

    many_to_many = [
        r for r in pdm.relationships if r.type is RelationshipType.MANY_TO_MANY
    ]
    assert len(many_to_many) == 1
    endpoints = {many_to_many[0].from_entity, many_to_many[0].to_entity}
    assert endpoints == {"products", "tags"}

    # The physical one-to-many edges are kept as well — the M:N edge is the
    # logical reading layered on top, not a replacement for the facts.
    physical = {
        (r.from_entity, r.from_column)
        for r in pdm.relationships
        if r.type is RelationshipType.ONE_TO_MANY
    }
    assert ("product_tags", "product_id") in physical
    assert ("product_tags", "tag_id") in physical


def test_one_to_one_relationship_is_typed_correctly(raw_tables: list[RawTable]) -> None:
    pdm = assemble_pdm(raw_tables)
    rel = next(r for r in pdm.relationships if r.from_entity == "user_profiles")
    assert rel.type is RelationshipType.ONE_TO_ONE
    assert (rel.to_entity, rel.to_column) == ("users", "id")


def test_empty_input_produces_an_empty_but_valid_model() -> None:
    pdm = assemble_pdm([])
    assert pdm.model_type == "PDM"
    assert pdm.entities == [] and pdm.relationships == []


def test_relationships_only_reference_known_entities(raw_tables: list[RawTable]) -> None:
    """No relationship may point at a table that is not in the model.

    A dangling endpoint would render as a floating edge in React Flow and break
    the LDM prompt's assumptions about what it is allowed to reference.
    """
    pdm = assemble_pdm(raw_tables)
    names = {e.name for e in pdm.entities}
    for rel in pdm.relationships:
        assert rel.from_entity in names, rel
        assert rel.to_entity in names, rel


def test_relationship_endpoints_reference_real_columns(raw_tables: list[RawTable]) -> None:
    pdm = assemble_pdm(raw_tables)
    for rel in pdm.relationships:
        source = pdm.entity(rel.from_entity)
        target = pdm.entity(rel.to_entity)
        assert source.column(rel.from_column) is not None, rel
        assert target.column(rel.to_column) is not None, rel
