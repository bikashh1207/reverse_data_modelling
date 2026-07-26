"""Deterministic LDM and CDM generation.

This is the fallback used when no ``ANTHROPIC_API_KEY`` is configured, and it
is what makes the demo runnable with nothing but Python installed.

It is not a replacement for the language model. It reproduces the reference
logical model because that model is *conservative* — it keeps physical entity
and attribute names, abstracting types and attaching business meaning from the
glossary rather than reinventing the vocabulary. The judgement calls it cannot
make on its own (which physical type is money versus a count, which entities
collapse into one business concept, how a relationship reads in prose) live in
``config/model_rules.yaml`` where an architect can review them.

Where Claude genuinely earns its place is an *unseen* dataset with no such
config and no curated glossary. That path is `services/claude_service.py`.
"""

from __future__ import annotations

import functools
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import yaml

from models.schemas import (
    CDM,
    LDM,
    CDMConcept,
    CDMRelationship,
    ColumnReference,
    GlossaryColumnEntry,
    GlossaryTerm,
    LDMAttribute,
    LDMEntity,
    LDMRelationship,
    LogicalType,
    PDM,
    RelationshipType,
)
from services.glossary_service import index_by_column

logger = logging.getLogger(__name__)

RULES_PATH = Path(__file__).resolve().parent.parent / "config" / "model_rules.yaml"


@functools.lru_cache(maxsize=4)
def load_rules(path: str | None = None) -> dict[str, Any]:
    target = Path(path) if path else RULES_PATH
    if not target.exists():
        logger.warning("Model rules not found at %s; using built-in defaults.", target)
        return {}
    return yaml.safe_load(target.read_text(encoding="utf-8")) or {}


# ---------------------------------------------------------------------------
# Type abstraction
# ---------------------------------------------------------------------------


def logical_type_for(
    table: str, column: str, physical_type: str, *, is_key: bool, rules: dict[str, Any]
) -> LogicalType:
    """Map a physical type to a logical one.

    Precedence: an explicit column override, then key-ness, then the type map.
    Keys are checked after overrides so a config entry can still force a
    specific rendering for a key column.
    """
    overrides = rules.get("logical_type_overrides") or {}
    for candidate in (f"{table}.{column}", f"*.{column}"):
        if candidate in overrides:
            return LogicalType(overrides[candidate])

    if is_key and rules.get("key_columns_are_identifiers", True):
        return LogicalType.IDENTIFIER

    base = str(physical_type or "").split("(")[0].split("<")[0].strip().upper()
    mapping = rules.get("logical_types") or {}
    if base in mapping:
        return LogicalType(mapping[base])

    logger.debug("No logical type mapping for %r on %s.%s; defaulting to Text.",
                 physical_type, table, column)
    return LogicalType.TEXT


# ---------------------------------------------------------------------------
# LDM
# ---------------------------------------------------------------------------


def build_ldm(
    pdm: PDM,
    glossary_columns: Sequence[GlossaryColumnEntry] = (),
    glossary_terms: Sequence[GlossaryTerm] = (),
    *,
    rules: dict[str, Any] | None = None,
) -> LDM:
    rules = rules if rules is not None else load_rules()
    ldm_rules = rules.get("ldm") or {}
    drop = {c.casefold() for c in (ldm_rules.get("drop_columns") or [])}
    column_index = index_by_column(glossary_columns)
    entity_rows = {
        e.business_entity.casefold(): e for e in glossary_columns if e.is_entity_row
    }
    table_to_entity = {
        e.table_name.casefold(): e.business_entity
        for e in glossary_columns
        if e.business_entity
    }
    terms_by_name = {t.term.casefold(): t for t in glossary_terms}

    entities: list[LDMEntity] = []
    for entity in pdm.entities:
        business_entity = table_to_entity.get(entity.name.casefold(), "")
        entity_row = entity_rows.get(business_entity.casefold())
        term = terms_by_name.get(business_entity.casefold())

        attributes: list[LDMAttribute] = []
        for column in entity.columns:
            if column.name.casefold() in drop:
                continue

            meta = column_index.get((entity.name.casefold(), column.name.casefold()))
            is_key = column.is_primary_key or column.is_foreign_key

            attributes.append(
                LDMAttribute(
                    name=column.name,
                    logical_type=logical_type_for(
                        entity.name, column.name, column.data_type, is_key=is_key, rules=rules
                    ),
                    is_primary_key=column.is_primary_key,
                    is_foreign_key=column.is_foreign_key,
                    references=(
                        ColumnReference(
                            table=_entity_name(column.references.table, table_to_entity, ldm_rules),
                            column=column.references.column,
                        )
                        if column.references
                        else None
                    ),
                    # Optionality is not in the DDL, so the glossary is the only
                    # source for it. Absent an entry, a primary key is required
                    # and everything else is optional.
                    required=(not meta.nullable) if meta else column.is_primary_key,
                    description=(meta.definition if meta else None) or None,
                    source_column=column.name,
                )
            )

        entities.append(
            LDMEntity(
                name=_style_name(entity.name, ldm_rules),
                domain=(entity_row.regulatory_tag if entity_row else None) or (
                    term.domain if term else None
                ),
                definition=(entity_row.definition if entity_row else None) or (
                    term.definition if term else None
                ),
                glossary_term=business_entity or None,
                source_entity=entity.name,
                attributes=attributes,
                is_junction=entity.is_junction,
                normalization_note=_normalization_note(entity, pdm),
            )
        )

    relationships = [
        LDMRelationship(
            from_entity=_style_name(rel.from_entity, ldm_rules),
            from_attribute=rel.from_column,
            to_entity=_style_name(rel.to_entity, ldm_rules),
            to_attribute=rel.to_column,
            type=rel.type,
            label=_relationship_label(rel.from_entity, rel.to_entity, table_to_entity, rules),
        )
        for rel in pdm.relationships
    ]

    return LDM(
        generated_at=datetime.now(timezone.utc), entities=entities, relationships=relationships
    )


def _style_name(table: str, ldm_rules: dict[str, Any]) -> str:
    style = ldm_rules.get("entity_name_style", "upper_snake")
    if style == "upper_snake":
        return table.upper()
    if style == "title":
        return " ".join(p.capitalize() for p in table.split("_"))
    return table


def _entity_name(
    table: str, table_to_entity: dict[str, str], ldm_rules: dict[str, Any]
) -> str:
    return _style_name(table, ldm_rules)


def _relationship_label(
    from_table: str, to_table: str, table_to_entity: dict[str, str], rules: dict[str, Any]
) -> str:
    labels = rules.get("relationship_labels") or {}
    verb = labels.get(f"{from_table}->{to_table}") or rules.get(
        "default_relationship_label", "relates to"
    )
    source = table_to_entity.get(from_table.casefold()) or _title(from_table)
    target = table_to_entity.get(to_table.casefold()) or _title(to_table)
    return f"{source} {verb} {target}"


def _title(table: str) -> str:
    return " ".join(part.capitalize() for part in table.split("_"))


def _normalization_note(entity: Any, pdm: PDM) -> str | None:
    """Flag structures a modeller should look at before signing the model off."""
    fk_count = sum(1 for c in entity.columns if c.is_foreign_key)

    if entity.is_junction:
        return (
            "Pure bridge table: carries only keys, so it can be collapsed into a "
            "many-to-many relationship in the conceptual model."
        )
    if fk_count >= 3:
        return (
            f"Associative entity with {fk_count} foreign keys and its own attributes. "
            "Retained as a first-class entity because collapsing it would discard "
            "business data."
        )
    if not entity.primary_keys:
        return "No primary key could be determined. Confirm the natural key before use."
    return None


# ---------------------------------------------------------------------------
# CDM
# ---------------------------------------------------------------------------


def build_cdm(
    ldm: LDM,
    glossary_terms: Sequence[GlossaryTerm] = (),
    *,
    rules: dict[str, Any] | None = None,
) -> CDM:
    """Collapse the logical model into business concepts by domain.

    Grouping on the glossary's business domain is the deterministic core:
    entities that a data steward has already placed in the same subject area
    are the ones that belong in the same concept. `collateral` and
    `collateral_allocation` both sit in Credit Risk Mitigation and collapse
    into one Collateral concept; `risk_assessment` and `risk_metric_snapshot`
    both sit in Risk Measurement and collapse into Risk Measurement.
    """
    rules = rules if rules is not None else load_rules()
    cdm_rules = rules.get("cdm") or {}
    concept_config = cdm_rules.get("concepts") or {}

    by_domain: dict[str, list[LDMEntity]] = {}
    for entity in ldm.entities:
        domain = entity.domain or "Unclassified"
        by_domain.setdefault(domain, []).append(entity)

    concepts: list[CDMConcept] = []
    entity_to_concept: dict[str, str] = {}

    for domain, members in sorted(by_domain.items()):
        config = concept_config.get(domain) or {}
        name = config.get("name") or _principal_entity_name(members)
        definition = _clean(config.get("definition")) or _merged_definition(members)
        attributes = config.get("attributes") or _derive_attributes(members)

        for member in members:
            entity_to_concept[member.name] = name

        concepts.append(
            CDMConcept(
                name=name,
                definition=definition,
                domain=domain,
                attributes=list(attributes),
                source_entities=[m.name for m in members],
            )
        )

    # Lift relationships to the concept level, dropping those that became
    # internal to a concept and de-duplicating the rest.
    label_config = cdm_rules.get("relationship_labels") or {}
    seen: set[tuple[str, str]] = set()
    relationships: list[CDMRelationship] = []

    for rel in ldm.relationships:
        source = entity_to_concept.get(rel.from_entity)
        target = entity_to_concept.get(rel.to_entity)
        if source is None or target is None:
            continue
        if source == target and rel.from_entity != rel.to_entity:
            # Both endpoints collapsed into the same concept — the relationship
            # is now internal and says nothing at the conceptual level.
            continue
        if (source, target) in seen:
            continue
        seen.add((source, target))

        relationships.append(
            CDMRelationship(
                **{
                    "from": source,
                    "to": target,
                    "label": label_config.get(f"{source}->{target}")
                    or rules.get("default_relationship_label", "relates to"),
                    "cardinality": _cardinality(rel.type),
                }
            )
        )

    return CDM(
        generated_at=datetime.now(timezone.utc), concepts=concepts, relationships=relationships
    )


def _principal_entity_name(members: Sequence[LDMEntity]) -> str:
    """The domain's public face: the entity others point at most.

    Falls back to the one with the most attributes, then to alphabetical, so
    the result is stable rather than dependent on dict ordering.
    """
    best = max(
        members,
        key=lambda e: (
            sum(1 for a in e.attributes if a.is_primary_key),
            len(e.attributes),
            e.name,
        ),
    )
    return _title(best.source_entity or best.name)


def _merged_definition(members: Sequence[LDMEntity]) -> str:
    definitions = [m.definition for m in members if m.definition]
    return definitions[0] if definitions else ""


def _derive_attributes(members: Sequence[LDMEntity]) -> list[str]:
    """Pick business-meaningful attribute names, excluding keys and plumbing."""
    names: list[str] = []
    for member in members:
        for attribute in member.attributes:
            if attribute.is_primary_key or attribute.is_foreign_key:
                continue
            if attribute.name.casefold() in {"source_system"}:
                continue
            pretty = _title(attribute.name)
            if pretty not in names:
                names.append(pretty)
    return names[:8]


def _cardinality(relationship: RelationshipType) -> str:
    return {
        RelationshipType.ONE_TO_ONE: "1:1",
        RelationshipType.ONE_TO_MANY: "1:N",
        RelationshipType.MANY_TO_MANY: "N:M",
    }[relationship]


def _clean(text: Any) -> str:
    return " ".join(str(text).split()) if text else ""
