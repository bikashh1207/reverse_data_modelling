"""Deterministic key and relationship inference over BigQuery metadata.

Everything here is a pure function over plain dicts. No network, no client, no
global state — which is what makes the whole PDM layer testable offline against
a recorded schema fixture.

The ordering principle throughout: **declared beats inferred**. BigQuery
supports unenforced PRIMARY KEY / FOREIGN KEY constraints, exposed through
``INFORMATION_SCHEMA``. When a warehouse team has taken the trouble to declare
them, those are facts and we use them. Name-matching heuristics only fill the
gaps, and every key we emit is tagged with which of the two it came from so the
UI can show the difference instead of presenting a guess as ground truth.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

# ---------------------------------------------------------------------------
# Naming utilities
# ---------------------------------------------------------------------------

# Warehouse layer prefixes that carry no entity meaning. Stripped before
# matching a column like `customer_id` against a table like `dim_customers`.
_TABLE_PREFIXES = ("dim_", "fact_", "fct_", "stg_", "staging_", "raw_", "tbl_", "t_", "src_")

# Suffixes that mark a column as a key reference.
_KEY_SUFFIXES = ("_id", "_key", "_sk", "_fk", "_pk", "_no", "_code")

# Columns that point at another row of the *same* table. These never resolve by
# name — `group_parent_id` matches no table called `group_parent` — so without a
# rule of their own, organisational hierarchies vanish from the model entirely.
_HIERARCHY_STEMS = frozenset(
    {
        "parent",
        "manager",
        "supervisor",
        "reports_to",
        "predecessor",
        "successor",
        "master",
        "root",
        "owner",
    }
)

# Words ending in 's' that are not plurals.
_NOT_PLURAL_ENDINGS = ("ss", "us", "is", "as", "os")

_IRREGULAR_PLURALS = {
    "people": "person",
    "children": "child",
    "men": "man",
    "women": "woman",
    "data": "datum",
    "addresses": "address",
}

# Columns that are bookkeeping rather than business content. Used only to
# decide whether a table is a *pure* bridge table.
_AUDIT_COLUMN_RE = re.compile(
    # An optional leading underscore, an audit verb, and an optional
    # time/actor suffix: created_at, _loaded_at, updated_by, ingested_date.
    r"^_?(created|updated|modified|inserted|loaded|ingested|deleted)(_?(at|on|date|time|timestamp|by|ts))?$"
    # Tool-generated bookkeeping columns.
    r"|^(etl|dbt|_airbyte)_.*$"
    r"|^_?is_deleted$",
    re.IGNORECASE,
)

_TYPE_FAMILIES = {
    "INT64": "numeric", "INTEGER": "numeric", "SMALLINT": "numeric", "BIGINT": "numeric",
    "TINYINT": "numeric", "BYTEINT": "numeric", "NUMERIC": "numeric", "DECIMAL": "numeric",
    "BIGNUMERIC": "numeric", "BIGDECIMAL": "numeric", "FLOAT64": "numeric", "FLOAT": "numeric",
    "STRING": "string", "BYTES": "bytes", "BOOL": "boolean", "BOOLEAN": "boolean",
    "DATE": "temporal", "DATETIME": "temporal", "TIMESTAMP": "temporal", "TIME": "temporal",
}


def singularize(word: str) -> str:
    """Best-effort English singularization, tuned for table names.

    Deliberately conservative: it must not mangle words that merely end in
    ``s`` (``status``, ``address``, ``analysis``), because turning ``status``
    into ``statu`` would produce phantom foreign keys.
    """
    lowered = word.lower()
    if lowered in _IRREGULAR_PLURALS:
        return _IRREGULAR_PLURALS[lowered]
    if lowered.endswith(_NOT_PLURAL_ENDINGS):
        return lowered
    if lowered.endswith("ies") and len(lowered) > 4:
        return lowered[:-3] + "y"
    if lowered.endswith(("ches", "shes", "xes", "zes", "sses")):
        return lowered[:-2]
    if lowered.endswith("s") and len(lowered) > 2:
        return lowered[:-1]
    return lowered


def strip_table_prefix(name: str) -> str:
    lowered = name.lower()
    for prefix in _TABLE_PREFIXES:
        if lowered.startswith(prefix) and len(lowered) > len(prefix):
            return lowered[len(prefix):]
    return lowered


def entity_key(table_name: str) -> str:
    """Canonical lookup key for a table: no layer prefix, singular."""
    return singularize(strip_table_prefix(table_name))


def strip_key_suffix(column_name: str) -> str | None:
    """``customer_id`` -> ``customer``. Returns None if there's no key suffix."""
    lowered = column_name.lower()
    for suffix in _KEY_SUFFIXES:
        if lowered.endswith(suffix) and len(lowered) > len(suffix):
            return lowered[: -len(suffix)]
    return None


def is_audit_column(name: str) -> bool:
    return bool(_AUDIT_COLUMN_RE.match(name.strip()))


def is_hierarchy_stem(stem: str) -> bool:
    """True when a key-column stem names a relationship to the same entity.

    Matches on whole underscore-separated words so ``group_parent`` and
    ``manager`` hit, while ``parental_leave_type`` or ``ownership_pct`` do not.
    """
    words = set(stem.lower().split("_"))
    if words & _HIERARCHY_STEMS:
        return True
    return stem.lower() in _HIERARCHY_STEMS


def type_family(data_type: str) -> str:
    base = re.split(r"[(<]", str(data_type).upper(), maxsplit=1)[0].strip()
    return _TYPE_FAMILIES.get(base, base.lower())


def types_compatible(left: str, right: str) -> bool:
    """Two columns can only be a key pair if their types are in the same family."""
    return type_family(left) == type_family(right)


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


@dataclass
class RawColumn:
    name: str
    data_type: str
    mode: str = "NULLABLE"
    description: str | None = None


@dataclass
class RawTable:
    name: str
    dataset: str
    columns: list[RawColumn] = field(default_factory=list)
    partition_column: str | None = None
    clustering_fields: list[str] = field(default_factory=list)
    row_count: int | None = None
    last_modified: Any = None

    def column(self, name: str) -> RawColumn | None:
        lowered = name.lower()
        return next((c for c in self.columns if c.name.lower() == lowered), None)


@dataclass
class DeclaredConstraints:
    """Constraints read from INFORMATION_SCHEMA. Authoritative when present."""

    primary_keys: dict[str, list[str]] = field(default_factory=dict)
    foreign_keys: list[dict[str, str]] = field(default_factory=list)

    def pk_for(self, table: str) -> list[str]:
        return self.primary_keys.get(table.lower(), [])


# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------


@dataclass
class KeyAssignment:
    column: str
    provenance: str  # "declared" | "heuristic"


@dataclass
class ForeignKey:
    from_table: str
    from_column: str
    to_table: str
    to_column: str
    provenance: str
    relationship: str  # RelationshipType value


# ---------------------------------------------------------------------------
# Primary keys
# ---------------------------------------------------------------------------


def infer_primary_keys(table: RawTable, declared: DeclaredConstraints) -> list[KeyAssignment]:
    """Resolve a table's primary key.

    Declared constraints win outright, including composite keys. Otherwise the
    candidates are tried in descending order of confidence and the first hit
    wins — we return at most one heuristic key, because guessing a *composite*
    key from names alone is not something we can do reliably.
    """
    declared_pk = declared.pk_for(table.name)
    if declared_pk:
        resolved = [table.column(c) for c in declared_pk]
        return [
            KeyAssignment(column=col.name, provenance="declared")
            for col in resolved
            if col is not None
        ]

    stem = entity_key(table.name)
    plural_stem = strip_table_prefix(table.name)

    # Ordered by how strongly each name implies "this is the identifier".
    candidates: list[str] = ["id", f"{stem}_id", f"{plural_stem}_id"]
    for suffix in ("_key", "_sk", "_pk"):
        candidates.append(f"{stem}{suffix}")
        candidates.append(f"{plural_stem}{suffix}")
    candidates.append(f"{stem}_no")

    seen: set[str] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        column = table.column(candidate)
        if column is not None and column.mode != "REPEATED":
            return [KeyAssignment(column=column.name, provenance="heuristic")]

    # Last resort: exactly one REQUIRED key-suffixed column and nothing else
    # competing for the role. Ambiguity here means we decline to guess — a
    # wrong primary key poisons every downstream relationship.
    required_keyish = [
        c
        for c in table.columns
        if c.mode == "REQUIRED"
        and strip_key_suffix(c.name) is not None
        and "." not in c.name
    ]
    if len(required_keyish) == 1:
        return [KeyAssignment(column=required_keyish[0].name, provenance="heuristic")]

    return []


# ---------------------------------------------------------------------------
# Foreign keys
# ---------------------------------------------------------------------------


def _build_table_index(tables: Sequence[RawTable]) -> dict[str, RawTable]:
    """Map every plausible spelling of a table name to that table.

    Both ``users`` and ``user`` resolve to the ``users`` table, so a column
    named ``user_id`` finds its target regardless of pluralization.
    """
    index: dict[str, RawTable] = {}
    for table in tables:
        for alias in {
            table.name.lower(),
            strip_table_prefix(table.name),
            entity_key(table.name),
        }:
            # First writer wins, so an exact table name is never shadowed by
            # another table's derived alias.
            index.setdefault(alias, table)
    return index


def infer_foreign_keys(
    tables: Sequence[RawTable],
    primary_keys: dict[str, list[KeyAssignment]],
    declared: DeclaredConstraints,
) -> list[ForeignKey]:
    """Resolve foreign keys across the selected tables."""
    index = _build_table_index(tables)
    by_name = {t.name.lower(): t for t in tables}
    results: list[ForeignKey] = []
    seen: set[tuple[str, str, str, str]] = set()

    # 1. Declared constraints first.
    for fk in declared.foreign_keys:
        from_table = by_name.get(str(fk.get("from_table", "")).lower())
        to_table = by_name.get(str(fk.get("to_table", "")).lower())
        if from_table is None or to_table is None:
            continue  # references a table outside the current selection
        from_col = from_table.column(str(fk.get("from_column", "")))
        to_col = to_table.column(str(fk.get("to_column", "")))
        if from_col is None or to_col is None:
            continue
        key = (from_table.name, from_col.name, to_table.name, to_col.name)
        if key in seen:
            continue
        seen.add(key)
        results.append(
            ForeignKey(
                from_table=from_table.name,
                from_column=from_col.name,
                to_table=to_table.name,
                to_column=to_col.name,
                provenance="declared",
                relationship=_relationship_type(from_table, from_col.name, primary_keys),
            )
        )

    # 2. Name-matching heuristics for everything still unaccounted for.
    for table in tables:
        pk_columns = {k.column.lower() for k in primary_keys.get(table.name, [])}
        for column in table.columns:
            if column.mode == "REPEATED":
                continue
            base = strip_key_suffix(column.name)
            if base is None:
                continue

            target = index.get(base) or index.get(singularize(base))
            if target is None and is_hierarchy_stem(base):
                # A hierarchy column points back at its own table: `group_parent_id`
                # on `customer` is the customer's parent company. It matches no
                # table by name, so only this rule can find it.
                target = table
            if target is None:
                continue
            if target.name == table.name and column.name.lower() in pk_columns:
                # This is the table's own surrogate key (`orders.order_id`),
                # which is a primary key, not a self-reference. A genuine
                # self-reference (`employees.manager_id`) is not a PK and does
                # fall through to be recorded below.
                continue

            target_pks = primary_keys.get(target.name, [])
            if len(target_pks) != 1:
                # No PK, or a composite PK that a single column cannot address.
                continue
            target_column = target.column(target_pks[0].column)
            if target_column is None:
                continue
            if not types_compatible(column.data_type, target_column.data_type):
                continue

            key = (table.name, column.name, target.name, target_column.name)
            if key in seen:
                continue
            seen.add(key)
            results.append(
                ForeignKey(
                    from_table=table.name,
                    from_column=column.name,
                    to_table=target.name,
                    to_column=target_column.name,
                    provenance="heuristic",
                    relationship=_relationship_type(table, column.name, primary_keys),
                )
            )

    return results


def _relationship_type(
    child: RawTable, child_column: str, primary_keys: dict[str, list[KeyAssignment]]
) -> str:
    """A child FK is normally the N side — unless it *is* the child's whole PK.

    ``user_profiles.user_id`` being both the primary key and the foreign key
    means at most one profile per user, i.e. one-to-one.
    """
    child_pks = primary_keys.get(child.name, [])
    if len(child_pks) == 1 and child_pks[0].column.lower() == child_column.lower():
        return "one-to-one"
    return "one-to-many"


# ---------------------------------------------------------------------------
# Junction / bridge tables
# ---------------------------------------------------------------------------


def detect_junction(
    table: RawTable,
    primary_keys: dict[str, list[KeyAssignment]],
    foreign_keys: Sequence[ForeignKey],
) -> bool:
    """True only for a *pure* bridge table.

    The bar is deliberately high: two or more foreign keys, and no business
    attributes beyond keys and audit columns. A table like ``order_items``,
    which carries ``sale_price`` and ``status`` alongside its four foreign
    keys, is an associative entity with its own attributes — collapsing it into
    a bare many-to-many edge would silently discard real data. Those tables are
    left as first-class entities, and the LDM prompt is handed the foreign-key
    counts so Claude can flag them for normalization review instead.
    """
    table_fks = [fk for fk in foreign_keys if fk.from_table == table.name]
    if len(table_fks) < 2:
        return False

    key_columns = {fk.from_column.lower() for fk in table_fks}
    key_columns |= {k.column.lower() for k in primary_keys.get(table.name, [])}

    for column in table.columns:
        if "." in column.name:  # nested leaf; parent already considered
            continue
        lowered = column.name.lower()
        if lowered in key_columns or is_audit_column(column.name):
            continue
        return False
    return True


def derive_many_to_many(
    junction: RawTable, foreign_keys: Sequence[ForeignKey]
) -> tuple[str, str, str, str] | None:
    """For a strict 2-FK bridge table, the pair of parents it connects."""
    table_fks = [fk for fk in foreign_keys if fk.from_table == junction.name]
    if len(table_fks) != 2:
        return None
    left, right = table_fks
    return (left.to_table, left.to_column, right.to_table, right.to_column)


# ---------------------------------------------------------------------------
# Nested field flattening
# ---------------------------------------------------------------------------


def flatten_schema_fields(fields: Iterable[Any], prefix: str = "") -> list[RawColumn]:
    """Flatten BigQuery RECORD/STRUCT fields into dotted leaf columns.

    ``google.cloud.bigquery.SchemaField`` objects nest arbitrarily. Reporting
    only top-level fields would silently drop most of the schema on any
    warehouse that uses structs, so each leaf is emitted as ``parent.child``.
    The RECORD container itself is emitted too, so the nesting stays visible.
    """
    flattened: list[RawColumn] = []
    for schema_field in fields:
        name = f"{prefix}{schema_field.name}"
        field_type = str(getattr(schema_field, "field_type", "") or "").upper()
        mode = str(getattr(schema_field, "mode", "") or "NULLABLE").upper()
        subfields = getattr(schema_field, "fields", ()) or ()

        flattened.append(
            RawColumn(
                name=name,
                data_type=field_type or "STRING",
                mode=mode,
                description=getattr(schema_field, "description", None),
            )
        )
        if field_type in {"RECORD", "STRUCT"} and subfields:
            flattened.extend(flatten_schema_fields(subfields, prefix=f"{name}."))
    return flattened
