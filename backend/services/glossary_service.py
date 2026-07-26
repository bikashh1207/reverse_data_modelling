"""Business glossary ingestion, normalization, and rollup.

Two glossary shapes are supported because both occur in practice:

* **Column-level** — one row per physical column, matching the ``data_glossary``
  table in the warehouse DDL. This is what a data-governance team maintains,
  and it is the richer of the two: it carries optionality, regulatory tagging,
  confidence, and open questions.
* **Term-level** — one row per business term with synonyms and a domain. This
  is the shape the LDM prompt consumes.

The two are not alternatives. A column-level glossary is *rolled up* into
term-level entries automatically, so uploading the detailed artefact gives you
both. The shape is detected from the header row, so callers do not have to
declare which one they are sending.
"""

from __future__ import annotations

import csv
import io
import json
import logging
from typing import Any, Iterable, Sequence

from models.schemas import GlossaryColumnEntry, GlossaryTerm

logger = logging.getLogger(__name__)

# Headers that identify a column-level glossary. Two hits is enough — real
# files rename things, and demanding an exact match makes the detector brittle.
_COLUMN_SHAPE_MARKERS = frozenset(
    {"physical_column", "table_name", "business_entity", "business_term", "regulatory_tag"}
)
_TERM_SHAPE_MARKERS = frozenset({"term", "synonyms", "domain", "source_tables"})

# Accepted spellings for each canonical field, so a file with slightly
# different headers still lands without a hand-written mapping.
_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "table_name": ("table_name", "table", "physical_table", "entity_table"),
    "physical_column": ("physical_column", "column", "column_name", "field", "attribute"),
    "data_type": ("data_type", "type", "datatype", "physical_type"),
    "is_nullable": ("is_nullable", "nullable", "optional", "is_optional"),
    "business_entity": ("business_entity", "entity", "subject_area"),
    "business_term": ("business_term", "term", "business_name", "logical_name"),
    "regulatory_tag": ("regulatory_tag", "regulation", "reg_tag", "compliance_tag", "domain"),
    "confidence": ("confidence", "confidence_level", "certainty"),
    "source_of_definition": ("source_of_definition", "source", "definition_source"),
    "definition": ("definition", "description", "business_definition", "meaning"),
    "open_question": ("open_question", "question", "issue", "follow_up"),
}

_TERM_ALIASES: dict[str, tuple[str, ...]] = {
    "term": ("term", "business_term", "name", "concept"),
    "definition": ("definition", "description", "meaning", "business_definition"),
    "synonyms": ("synonyms", "aliases", "also_known_as", "alternate_names"),
    "source_tables": ("source_tables", "tables", "physical_tables", "source"),
    "domain": ("domain", "business_domain", "subject_area", "area"),
}


class GlossaryParseError(ValueError):
    """Raised when a glossary upload cannot be read at all."""


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def read_rows(content: bytes, filename: str | None = None) -> list[dict[str, Any]]:
    """Read CSV, Excel, or JSON bytes into a list of dicts."""
    name = (filename or "").lower()

    if name.endswith((".xlsx", ".xlsm", ".xls")):
        return _read_excel(content)
    if name.endswith(".json"):
        return _read_json(content)
    if name.endswith((".csv", ".tsv", ".txt")) or not name:
        try:
            return _read_csv(content)
        except GlossaryParseError:
            # An unnamed upload might still be JSON.
            return _read_json(content)

    # Unknown extension: sniff the content instead of refusing.
    stripped = content.lstrip()[:1]
    if stripped in (b"{", b"["):
        return _read_json(content)
    return _read_csv(content)


def _read_csv(content: bytes) -> list[dict[str, Any]]:
    text = _decode(content)
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel  # single-column files defeat the sniffer
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise GlossaryParseError("The file has no header row.")
    return [dict(row) for row in reader]


def _read_json(content: bytes) -> list[dict[str, Any]]:
    try:
        payload = json.loads(_decode(content))
    except json.JSONDecodeError as exc:
        raise GlossaryParseError(f"Not valid JSON: {exc}") from exc

    if isinstance(payload, dict):
        for key in ("terms", "columns", "rows", "data", "glossary"):
            if isinstance(payload.get(key), list):
                payload = payload[key]
                break
        else:
            payload = [payload]
    if not isinstance(payload, list):
        raise GlossaryParseError("Expected a JSON array of glossary rows.")
    return [row for row in payload if isinstance(row, dict)]


def _read_excel(content: bytes) -> list[dict[str, Any]]:
    try:
        import pandas as pd
    except ImportError as exc:  # pragma: no cover - pandas is a declared dependency
        raise GlossaryParseError("Reading Excel requires pandas and openpyxl.") from exc

    frame = pd.read_excel(io.BytesIO(content))
    frame = frame.where(frame.notna(), "")
    return frame.to_dict(orient="records")


def _decode(content: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise GlossaryParseError("Could not decode the file as text.")


# ---------------------------------------------------------------------------
# Shape detection and mapping
# ---------------------------------------------------------------------------


def detect_shape(
    rows: Sequence[dict[str, Any]], mapping: dict[str, str] | None = None
) -> str:
    """Return ``"column"`` or ``"term"``.

    Detection resolves headers through the alias tables rather than matching
    canonical names literally, so a file with headers like ``Table`` /
    ``Column`` / ``Entity`` is recognised without the caller having to spell
    out a mapping. When a mapping *is* supplied it settles the question
    outright — the caller has told us what the columns mean.
    """
    if not rows:
        raise GlossaryParseError("The glossary is empty.")

    if mapping:
        keys = set(mapping)
        if keys & {"physical_column", "table_name", "business_entity", "business_term"}:
            return "column"
        if keys & {"term", "synonyms", "source_tables"}:
            return "term"

    headers = {_slug(key) for key in rows[0]}
    resolved_column = {
        field for field, aliases in _COLUMN_ALIASES.items() if headers & set(aliases)
    }
    resolved_term = {field for field, aliases in _TERM_ALIASES.items() if headers & set(aliases)}

    # A table name *and* a column name together are decisive: no term-level
    # glossary carries both.
    if {"table_name", "physical_column"} <= resolved_column:
        return "column"
    if "term" in resolved_term:
        return "term"
    if resolved_column & {"table_name", "physical_column"}:
        return "column"

    raise GlossaryParseError(
        "Could not tell whether this is a column-level or term-level glossary. "
        f"Headers seen: {sorted(headers)}. Supply an explicit column mapping."
    )


def _slug(name: Any) -> str:
    return str(name).strip().lower().replace(" ", "_").replace("-", "_")


def _build_lookup(
    rows: Sequence[dict[str, Any]],
    aliases: dict[str, tuple[str, ...]],
    mapping: dict[str, str] | None,
) -> dict[str, str]:
    """Map canonical field -> the actual header present in the file."""
    headers = {_slug(key): key for key in (rows[0] if rows else {})}
    resolved: dict[str, str] = {}

    for canonical, candidates in aliases.items():
        if mapping and canonical in mapping and mapping[canonical] in (rows[0] if rows else {}):
            resolved[canonical] = mapping[canonical]
            continue
        for candidate in candidates:
            if candidate in headers:
                resolved[canonical] = headers[candidate]
                break
    return resolved


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------


def parse_column_glossary(
    rows: Sequence[dict[str, Any]], mapping: dict[str, str] | None = None
) -> tuple[list[GlossaryColumnEntry], list[str]]:
    lookup = _build_lookup(rows, _COLUMN_ALIASES, mapping)
    warnings: list[str] = []

    if "table_name" not in lookup:
        raise GlossaryParseError(
            "A column-level glossary needs a table name column; none of "
            f"{_COLUMN_ALIASES['table_name']} was found."
        )

    entries: list[GlossaryColumnEntry] = []
    seen: set[tuple[str, str]] = set()

    for index, row in enumerate(rows, start=2):  # +2: header row plus 1-based
        values = {field: row.get(header, "") for field, header in lookup.items()}
        table = str(values.get("table_name", "")).strip()
        if not table:
            warnings.append(f"Row {index}: no table name, skipped.")
            continue

        entry = GlossaryColumnEntry.model_validate(values)
        key = (entry.table_name.casefold(), entry.physical_column.casefold())
        if key in seen:
            warnings.append(
                f"Row {index}: duplicate entry for {entry.table_name}.{entry.physical_column}"
                " — the later row wins."
            )
            entries = [
                e
                for e in entries
                if (e.table_name.casefold(), e.physical_column.casefold()) != key
            ]
        seen.add(key)
        entries.append(entry)

    return entries, warnings


def parse_term_glossary(
    rows: Sequence[dict[str, Any]], mapping: dict[str, str] | None = None
) -> tuple[list[GlossaryTerm], list[str]]:
    lookup = _build_lookup(rows, _TERM_ALIASES, mapping)
    warnings: list[str] = []

    if "term" not in lookup:
        raise GlossaryParseError(
            f"A term-level glossary needs a term column; none of {_TERM_ALIASES['term']} was found."
        )

    terms: list[GlossaryTerm] = []
    seen: set[str] = set()

    for index, row in enumerate(rows, start=2):
        values = {field: row.get(header, "") for field, header in lookup.items()}
        term = GlossaryTerm.model_validate(values)
        if not term.term:
            warnings.append(f"Row {index}: blank term, skipped.")
            continue

        key = term.term.casefold()
        if key in seen:
            warnings.append(f"Row {index}: duplicate term {term.term!r} — the later row wins.")
            terms = [t for t in terms if t.term.casefold() != key]
        seen.add(key)
        terms.append(term)

    return terms, warnings


# ---------------------------------------------------------------------------
# Rollup
# ---------------------------------------------------------------------------


def rollup_to_terms(entries: Iterable[GlossaryColumnEntry]) -> list[GlossaryTerm]:
    """Collapse column rows into one business term per entity.

    The entity's definition comes from its dedicated entity row (the one with
    no ``physical_column``) where present, and its domain from that row's
    ``regulatory_tag``. Falling back to a column row's definition would put a
    column's meaning on the entity, which reads badly in the LDM.
    """
    by_entity: dict[str, list[GlossaryColumnEntry]] = {}
    for entry in entries:
        name = entry.business_entity or entry.table_name
        if not name:
            continue
        by_entity.setdefault(name, []).append(entry)

    terms: list[GlossaryTerm] = []
    for entity, rows in sorted(by_entity.items()):
        entity_row = next((r for r in rows if r.is_entity_row), None)
        tables = sorted({r.table_name for r in rows if r.table_name})

        definition = entity_row.definition if entity_row else ""
        domain = entity_row.regulatory_tag if entity_row else ""

        # Synonyms: the physical table names the entity maps to, which is what
        # actually helps the LDM stage resolve `credit_exposure` to "Credit
        # Exposure" without guessing.
        synonyms = sorted({t for t in tables if t.casefold() != entity.casefold()})

        terms.append(
            GlossaryTerm(
                term=entity,
                definition=definition,
                synonyms=synonyms,
                source_tables=tables,
                domain=domain,
            )
        )
    return terms


def index_by_column(
    entries: Iterable[GlossaryColumnEntry],
) -> dict[tuple[str, str], GlossaryColumnEntry]:
    """Index column entries by (table, column), both case-folded."""
    return {
        (e.table_name.casefold(), e.physical_column.casefold()): e
        for e in entries
        if not e.is_entity_row
    }


def ingest(
    content: bytes,
    filename: str | None = None,
    mapping: dict[str, str] | None = None,
) -> tuple[str, list[GlossaryColumnEntry], list[GlossaryTerm], list[str]]:
    """Read and normalize an upload of either shape.

    Returns ``(shape, column_entries, terms, warnings)``. For a column-level
    upload the terms are derived; for a term-level upload the column list is
    empty.
    """
    rows = read_rows(content, filename)
    if not rows:
        raise GlossaryParseError("The glossary contains no rows.")

    shape = detect_shape(rows, mapping)
    if shape == "column":
        entries, warnings = parse_column_glossary(rows, mapping)
        return shape, entries, rollup_to_terms(entries), warnings

    terms, warnings = parse_term_glossary(rows, mapping)
    return shape, [], terms, warnings
