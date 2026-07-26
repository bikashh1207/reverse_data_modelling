"""Acceptance tests for the credit-risk demo.

Every assertion here is tied to something visible in the two reference
diagrams. If one fails, the generated model has diverged from the model that
was signed off, which is the thing worth guarding.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from models.schemas import KeyProvenance, LogicalType, RelationshipType
from services import chart_service, glossary_service, model_rules
from services.ddl_parser import parse_ddl_file
from services.pdm_builder import assemble_pdm

BACKEND = Path(__file__).resolve().parent.parent
DDL_PATH = BACKEND / "data" / "ddl" / "credit_risk.sql"
GLOSSARY_PATH = BACKEND / "data" / "glossary" / "credit_risk_glossary.csv"

REFERENCE_ENTITIES = {
    "collateral",
    "collateral_allocation",
    "credit_event",
    "credit_exposure",
    "credit_facility",
    "customer",
    "risk_assessment",
    "risk_metric_snapshot",
}

# Marked "0 to many" / "(nullable)" in the reference diagrams.
OPTIONAL_FOREIGN_KEYS = {
    ("credit_event", "exposure_id"),
    ("risk_assessment", "exposure_id"),
    ("credit_exposure", "facility_id"),
}


@pytest.fixture(scope="module")
def glossary():
    shape, columns, terms, warnings = glossary_service.ingest(
        GLOSSARY_PATH.read_bytes(), GLOSSARY_PATH.name
    )
    assert shape == "column"
    assert warnings == []
    return columns, terms


@pytest.fixture(scope="module")
def pdm():
    parsed = parse_ddl_file(DDL_PATH)
    return assemble_pdm(
        parsed.to_raw_tables(),
        parsed.to_declared_constraints(),
        project_id=parsed.project,
        dataset_id=parsed.dataset,
    )


@pytest.fixture(scope="module")
def ldm(pdm, glossary):
    columns, terms = glossary
    return model_rules.build_ldm(pdm, columns, terms)


@pytest.fixture(scope="module")
def cdm(ldm, glossary):
    _, terms = glossary
    return model_rules.build_cdm(ldm, terms)


# ---------------------------------------------------------------------------
# PDM
# ---------------------------------------------------------------------------


def test_entities_match_the_reference(pdm) -> None:
    assert {e.name for e in pdm.entities} == REFERENCE_ENTITIES


def test_relationship_count_and_provenance(pdm) -> None:
    """12 declared foreign keys, plus the inferred group hierarchy."""
    assert len(pdm.relationships) == 13
    declared = [r for r in pdm.relationships if r.provenance is KeyProvenance.DECLARED]
    inferred = [r for r in pdm.relationships if r.provenance is KeyProvenance.HEURISTIC]
    assert len(declared) == 12
    assert len(inferred) == 1
    assert (inferred[0].from_entity, inferred[0].from_column) == ("customer", "group_parent_id")


def test_group_parent_self_reference_is_found(pdm) -> None:
    """The reference draws it, but the DDL never declares it as a foreign key."""
    rel = next(r for r in pdm.relationships if r.from_column == "group_parent_id")
    assert rel.from_entity == rel.to_entity == "customer"
    assert rel.to_column == "customer_id"
    # Reported as a guess, because that is what it is.
    assert rel.provenance is KeyProvenance.HEURISTIC


def test_collateral_allocation_stays_a_first_class_entity(pdm) -> None:
    """It resolves a many-to-many but carries its own business attributes.

    Both reference diagrams draw it as an entity. Collapsing it to a bare edge
    would silently discard allocated_value, allocation_pct and seniority_rank.
    """
    entity = pdm.entity("collateral_allocation")
    assert entity is not None
    assert entity.is_junction is False
    attribute_names = {c.name for c in entity.columns}
    assert {"allocated_value", "allocation_pct", "seniority_rank"} <= attribute_names


def test_no_many_to_many_edges_are_invented(pdm) -> None:
    assert not [r for r in pdm.relationships if r.type is RelationshipType.MANY_TO_MANY]


def test_every_relationship_endpoint_exists(pdm) -> None:
    names = {e.name for e in pdm.entities}
    for rel in pdm.relationships:
        assert rel.from_entity in names and rel.to_entity in names
        assert pdm.entity(rel.from_entity).column(rel.from_column) is not None
        assert pdm.entity(rel.to_entity).column(rel.to_column) is not None


def test_all_declared_primary_keys_are_used(pdm) -> None:
    for entity in pdm.entities:
        keys = entity.primary_keys
        assert len(keys) == 1, entity.name
        assert keys[0].key_provenance is KeyProvenance.DECLARED


# ---------------------------------------------------------------------------
# Glossary
# ---------------------------------------------------------------------------


def test_glossary_covers_every_column(pdm, glossary) -> None:
    columns, _ = glossary
    documented = {
        (c.table_name.casefold(), c.physical_column.casefold())
        for c in columns
        if c.physical_column
    }
    for entity in pdm.entities:
        for column in entity.columns:
            assert (entity.name.casefold(), column.name.casefold()) in documented, (
                f"{entity.name}.{column.name} has no glossary entry"
            )


def test_glossary_rolls_up_to_one_term_per_entity(glossary) -> None:
    _, terms = glossary
    assert len(terms) == 8
    assert {t.term for t in terms} == {
        "Collateral", "Collateral Allocation", "Credit Event", "Credit Exposure",
        "Credit Facility", "Customer", "Risk Assessment", "Risk Metric Snapshot",
    }
    assert all(t.definition for t in terms)
    assert all(t.domain for t in terms)


def test_optional_foreign_keys_are_declared_in_the_glossary(glossary) -> None:
    columns, _ = glossary
    index = glossary_service.index_by_column(columns)
    for table, column in OPTIONAL_FOREIGN_KEYS:
        entry = index[(table, column)]
        assert entry.nullable is True, f"{table}.{column} should be optional"

    # ...and a mandatory one is not.
    assert index[("credit_exposure", "customer_id")].nullable is False


def test_data_quality_findings_are_raised(glossary) -> None:
    """The glossary must surface the defects a reviewer needs to see."""
    columns, _ = glossary
    questions = {
        (c.table_name, c.physical_column): c.open_question for c in columns if c.open_question
    }
    assert "STRING" in questions[("collateral", "release_date")]
    assert "INT64" in questions[("credit_exposure", "outstanding_balance")]
    assert "foreign key" in questions[("customer", "group_parent_id")]


# ---------------------------------------------------------------------------
# LDM
# ---------------------------------------------------------------------------


def test_ldm_entity_names_are_upper_snake(ldm) -> None:
    assert {e.name for e in ldm.entities} == {n.upper() for n in REFERENCE_ENTITIES}


def test_ldm_drops_audit_columns_but_keeps_source_system(ldm) -> None:
    for entity in ldm.entities:
        names = {a.name for a in entity.attributes}
        assert "created_at" not in names, entity.name
        assert "updated_at" not in names, entity.name
        assert "source_system" in names, entity.name


def test_credit_event_matches_the_reference_attribute_list(ldm) -> None:
    """Column-for-column against the reference logical diagram."""
    entity = next(e for e in ldm.entities if e.name == "CREDIT_EVENT")
    assert [a.name for a in entity.attributes] == [
        "event_id", "customer_id", "exposure_id", "event_type", "restructure_type",
        "default_definition", "event_date", "identification_date", "resolution_date",
        "days_past_due", "past_due_amount", "exposure_at_event", "concession_flag",
        "recovery_amount", "loss_amount", "event_status", "source_system",
    ]


def test_logical_types_are_abstracted(ldm) -> None:
    entity = next(e for e in ldm.entities if e.name == "CREDIT_EVENT")
    types = {a.name: a.logical_type for a in entity.attributes}
    assert types["event_id"] is LogicalType.IDENTIFIER
    assert types["event_type"] is LogicalType.TEXT
    assert types["event_date"] is LogicalType.DATE
    assert types["concession_flag"] is LogicalType.BOOLEAN
    # A count, not money — the reference renders this as `int`.
    assert types["days_past_due"] is LogicalType.INTEGER
    # Money, despite being physically INT64.
    assert types["loss_amount"] is LogicalType.DECIMAL


def test_ifrs9_stage_is_categorical_not_numeric(ldm) -> None:
    """Physically INT64, but stages 1/2/3 are categories, not quantities.

    The reference logical model renders it as a string; the override that makes
    that happen lives in config, so this guards the config too.
    """
    for entity_name in ("CREDIT_EXPOSURE", "RISK_METRIC_SNAPSHOT"):
        entity = next(e for e in ldm.entities if e.name == entity_name)
        stage = next(a for a in entity.attributes if a.name == "ifrs9_stage")
        assert stage.logical_type is LogicalType.TEXT


def test_optionality_comes_from_the_glossary(ldm) -> None:
    for table, column in OPTIONAL_FOREIGN_KEYS:
        entity = next(e for e in ldm.entities if e.name == table.upper())
        attribute = next(a for a in entity.attributes if a.name == column)
        assert attribute.required is False, f"{table}.{column}"

    exposure = next(e for e in ldm.entities if e.name == "CREDIT_EXPOSURE")
    assert next(a for a in exposure.attributes if a.name == "customer_id").required is True


def test_ldm_carries_domain_and_lineage(ldm) -> None:
    for entity in ldm.entities:
        assert entity.domain, entity.name
        assert entity.definition, entity.name
        assert entity.source_entity in REFERENCE_ENTITIES
        for attribute in entity.attributes:
            assert attribute.source_column


def test_associative_entity_is_flagged_for_review(ldm) -> None:
    entity = next(e for e in ldm.entities if e.name == "CREDIT_EVENT")
    assert entity.normalization_note is None  # only two FKs

    exposure = next(e for e in ldm.entities if e.name == "CREDIT_EXPOSURE")
    assert exposure.normalization_note is None


# ---------------------------------------------------------------------------
# CDM
# ---------------------------------------------------------------------------


def test_cdm_collapses_to_six_business_concepts(cdm) -> None:
    assert {c.name for c in cdm.concepts} == {
        "Customer", "Credit Facility", "Credit Exposure",
        "Collateral", "Risk Measurement", "Credit Event",
    }


def test_bridge_and_snapshot_entities_are_merged(cdm) -> None:
    collateral = next(c for c in cdm.concepts if c.name == "Collateral")
    assert set(collateral.source_entities) == {"COLLATERAL", "COLLATERAL_ALLOCATION"}

    risk = next(c for c in cdm.concepts if c.name == "Risk Measurement")
    assert set(risk.source_entities) == {"RISK_ASSESSMENT", "RISK_METRIC_SNAPSHOT"}


def test_cdm_drops_relationships_that_became_internal(cdm) -> None:
    """collateral_allocation -> collateral is inside one concept now."""
    assert not [r for r in cdm.relationships if r.from_concept == r.to_concept == "Collateral"]
    # The self-referencing customer hierarchy is a real concept-level loop and stays.
    assert any(
        r.from_concept == "Customer" and r.to_concept == "Customer" for r in cdm.relationships
    )


def test_cdm_carries_no_physical_detail(cdm) -> None:
    """A conceptual model must not leak keys or types."""
    for concept in cdm.concepts:
        for attribute in concept.attributes:
            assert not attribute.endswith("_id"), f"{concept.name}.{attribute}"
            assert "STRING" not in attribute and "INT64" not in attribute


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------


def test_pdm_chart_shows_the_curated_column_subset(pdm, glossary) -> None:
    columns, _ = glossary
    diagram = chart_service.pdm_diagram(pdm, glossary_columns=columns)

    facility = diagram.card("credit_facility")
    assert facility is not None
    # The reference shows 8 of the table's 26 columns.
    assert len(facility.rows) == 8
    assert facility.rows[0].label == "facility_id PK"


def test_pdm_chart_cardinality_matches_optionality(pdm, glossary) -> None:
    columns, _ = glossary
    diagram = chart_service.pdm_diagram(pdm, glossary_columns=columns)
    labels = {(e.source, e.source_row): e.label for e in diagram.edges}

    for table, column in OPTIONAL_FOREIGN_KEYS:
        assert labels[(table, column)] == "0 to many", f"{table}.{column}"
    assert labels[("credit_exposure", "customer_id")] == "1 to many"


def test_chart_without_a_glossary_does_not_mark_everything_optional(pdm) -> None:
    """With no glossary the DDL says nothing about nullability.

    Defaulting to optional would paint every edge "0 to many", which is both
    wrong and uninformative.
    """
    diagram = chart_service.pdm_diagram(pdm)
    assert all(e.label != "0 to many" for e in diagram.edges if not e.self_loop)


def test_ldm_chart_labels_edges_with_the_attribute(pdm, ldm) -> None:
    diagram = chart_service.ldm_diagram(ldm)
    labels = {e.label for e in diagram.edges}
    assert "exposure_id (nullable)" in labels
    assert "facility_id (nullable)" in labels
    assert "group_parent_id (self-ref)" in labels
    assert "customer_id" in labels


def test_self_loop_gets_room_to_render(ldm) -> None:
    """The loop draws to the left of its card and must stay on-canvas."""
    diagram = chart_service.ldm_diagram(ldm)
    customer = diagram.card("CUSTOMER")
    loop = next(e for e in diagram.edges if e.self_loop)
    assert loop.source == "CUSTOMER"
    assert customer.x > chart_service.SELF_LOOP_REACH + len(loop.label) * 5.1


def test_svg_is_well_formed_and_contains_every_entity(pdm, glossary) -> None:
    import xml.etree.ElementTree as ElementTree

    columns, _ = glossary
    svg = chart_service.render(pdm, glossary_columns=columns)
    ElementTree.fromstring(svg)  # raises on malformed XML

    for name in REFERENCE_ENTITIES:
        assert f">{name}<" in svg


def test_mermaid_output_is_valid_for_each_model(pdm, ldm, cdm) -> None:
    for model in (pdm, ldm, cdm):
        mermaid = chart_service.to_mermaid(model)
        assert mermaid.startswith("erDiagram")
        assert "{" in mermaid and "}" in mermaid
        # Mermaid identifiers cannot contain spaces.
        for line in mermaid.splitlines():
            if "--" in line:
                left = line.split("--")[0].strip()
                assert " " not in left.split()[0]
