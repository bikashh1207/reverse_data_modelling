"""Assemble a :class:`PDM` from raw table metadata plus declared constraints.

Kept free of any ``google.cloud`` import so the whole assembly step — not just
the individual heuristics — can be exercised in tests without the BigQuery SDK
or a network.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence

from models.schemas import (
    PDM,
    ColumnReference,
    FieldMode,
    KeyProvenance,
    PDMColumn,
    PDMEntity,
    PDMRelationship,
    RelationshipType,
)
from services.inference import (
    DeclaredConstraints,
    ForeignKey,
    KeyAssignment,
    RawTable,
    derive_many_to_many,
    detect_junction,
    infer_foreign_keys,
    infer_primary_keys,
)


def assemble_pdm(
    tables: Sequence[RawTable],
    declared: DeclaredConstraints | None = None,
    *,
    project_id: str | None = None,
    dataset_id: str | None = None,
) -> PDM:
    declared = declared or DeclaredConstraints()

    primary_keys: dict[str, list[KeyAssignment]] = {
        table.name: infer_primary_keys(table, declared) for table in tables
    }
    foreign_keys: list[ForeignKey] = infer_foreign_keys(tables, primary_keys, declared)

    fk_index: dict[tuple[str, str], ForeignKey] = {
        (fk.from_table, fk.from_column.lower()): fk for fk in foreign_keys
    }

    entities: list[PDMEntity] = []
    for table in tables:
        pk_columns = {k.column.lower(): k for k in primary_keys.get(table.name, [])}
        columns: list[PDMColumn] = []

        for raw in table.columns:
            lowered = raw.name.lower()
            pk = pk_columns.get(lowered)
            fk = fk_index.get((table.name, lowered))

            # A column can be both (a junction table's composite key members
            # are simultaneously primary and foreign keys). When the two
            # disagree on provenance, report the weaker one so the UI never
            # overstates confidence.
            provenance: KeyProvenance | None = None
            if pk and fk:
                provenance = (
                    KeyProvenance.DECLARED
                    if pk.provenance == "declared" and fk.provenance == "declared"
                    else KeyProvenance.HEURISTIC
                )
            elif pk:
                provenance = KeyProvenance(pk.provenance)
            elif fk:
                provenance = KeyProvenance(fk.provenance)

            columns.append(
                PDMColumn(
                    name=raw.name,
                    data_type=raw.data_type,
                    mode=_coerce_mode(raw.mode),
                    is_primary_key=pk is not None,
                    is_foreign_key=fk is not None,
                    references=(
                        ColumnReference(table=fk.to_table, column=fk.to_column) if fk else None
                    ),
                    description=raw.description,
                    key_provenance=provenance,
                )
            )

        entities.append(
            PDMEntity(
                name=table.name,
                schema=table.dataset,
                columns=columns,
                partition_column=table.partition_column,
                clustering_fields=list(table.clustering_fields),
                row_count=table.row_count,
                last_modified=table.last_modified,
                is_junction=detect_junction(table, primary_keys, foreign_keys),
            )
        )

    relationships: list[PDMRelationship] = [
        PDMRelationship(
            from_entity=fk.from_table,
            from_column=fk.from_column,
            to_entity=fk.to_table,
            to_column=fk.to_column,
            type=RelationshipType(fk.relationship),
            provenance=KeyProvenance(fk.provenance),
        )
        for fk in foreign_keys
    ]

    # A pure bridge table also implies a direct many-to-many between the two
    # entities it joins. The per-column one-to-many edges above remain — they
    # are the physical truth — and this adds the logical edge on top, which is
    # what a reader of the diagram actually wants to see.
    entity_by_name = {e.name: e for e in entities}
    for table in tables:
        entity = entity_by_name.get(table.name)
        if entity is None or not entity.is_junction:
            continue
        pair = derive_many_to_many(table, foreign_keys)
        if pair is None:
            continue
        left_table, left_column, right_table, right_column = pair
        relationships.append(
            PDMRelationship(
                from_entity=left_table,
                from_column=left_column,
                to_entity=right_table,
                to_column=right_column,
                type=RelationshipType.MANY_TO_MANY,
                provenance=KeyProvenance.HEURISTIC,
            )
        )

    return PDM(
        project_id=project_id,
        dataset_id=dataset_id,
        generated_at=datetime.now(timezone.utc),
        entities=entities,
        relationships=relationships,
    )


def _coerce_mode(mode: str) -> FieldMode:
    try:
        return FieldMode(str(mode or "NULLABLE").upper())
    except ValueError:
        return FieldMode.NULLABLE
