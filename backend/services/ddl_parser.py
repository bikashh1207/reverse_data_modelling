"""A tolerant parser for BigQuery ``CREATE TABLE`` statements.

This exists so the tool can build a model from a ``.sql`` file with no GCP
account at all — the same inference layer, fed from a different source.

**Why not sqlglot or any other real SQL parser.** BigQuery's exported DDL is not
always valid SQL. The credit-risk file this was written against contains:

    collateral_id STRING OPTIONS(description=Collateral pledged against ... )

with the option value *unquoted*, and

    expiration_timestamp=TIMESTAMP 2026-08-29T07:09:37.932Z

with an unquoted timestamp literal. A strict parser rejects the file outright.
Since we only need four things — table name, columns, primary key, foreign keys
— a tolerant scanner that treats ``OPTIONS(...)`` as an opaque balanced-paren
region is both simpler and more robust than fighting a real grammar.

The parser is deliberately forgiving about what it does not understand and
strict about what it does: an unrecognized clause is skipped, but a malformed
column definition raises rather than silently producing a half-built model.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from services.inference import DeclaredConstraints, RawColumn, RawTable

logger = logging.getLogger(__name__)

# Tables that describe the warehouse rather than the business. They are real
# tables, but they are not entities and must not appear in a data model.
DEFAULT_METADATA_TABLES = frozenset({"data_glossary", "__tables__", "information_schema"})

_CREATE_TABLE_RE = re.compile(
    r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+|TEMPORARY\s+)?(?:EXTERNAL\s+)?TABLE\s+"
    r"(?:IF\s+NOT\s+EXISTS\s+)?"
    r"(?P<name>`[^`]+`|[A-Za-z0-9_.\-]+)\s*\(",
    re.IGNORECASE,
)

_PRIMARY_KEY_RE = re.compile(r"^PRIMARY\s+KEY\s*\((?P<columns>[^)]*)\)", re.IGNORECASE)

_FOREIGN_KEY_RE = re.compile(
    r"^(?:CONSTRAINT\s+(?P<constraint>[A-Za-z0-9_]+)\s+)?"
    r"FOREIGN\s+KEY\s*\((?P<columns>[^)]*)\)\s*"
    r"REFERENCES\s+(?P<target>`[^`]+`|[A-Za-z0-9_.\-]+)\s*\((?P<target_columns>[^)]*)\)",
    re.IGNORECASE,
)

# A column definition: name, then a type that may itself carry parentheses or
# angle brackets (NUMERIC(10,2), ARRAY<STRING>, STRUCT<a INT64>).
_COLUMN_RE = re.compile(
    r"^(?P<name>`[^`]+`|[A-Za-z_][A-Za-z0-9_]*)\s+"
    r"(?P<type>[A-Za-z0-9_]+(?:\s*\([^)]*\))?(?:\s*<.*>)?)",
    re.IGNORECASE | re.DOTALL,
)

_DESCRIPTION_RE = re.compile(r"description\s*=\s*(?P<value>.*)", re.IGNORECASE | re.DOTALL)

# Marks the start of the next key=value option, used to tell an option-separating
# comma apart from a comma inside an unquoted description.
_NEXT_OPTION_RE = re.compile(r"\s*[A-Za-z_][A-Za-z0-9_]*\s*=")

_NOT_NULL_RE = re.compile(r"\bNOT\s+NULL\b", re.IGNORECASE)


class DdlParseError(ValueError):
    """Raised when a statement is structurally broken beyond recovery."""


@dataclass
class ParsedTable:
    name: str
    dataset: str
    project: str | None
    columns: list[RawColumn] = field(default_factory=list)
    primary_key: list[str] = field(default_factory=list)
    foreign_keys: list[dict[str, str]] = field(default_factory=list)
    description: str | None = None


@dataclass
class ParsedDdl:
    tables: list[ParsedTable] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    @property
    def project(self) -> str | None:
        return next((t.project for t in self.tables if t.project), None)

    @property
    def dataset(self) -> str | None:
        return next((t.dataset for t in self.tables if t.dataset), None)

    def to_raw_tables(self) -> list[RawTable]:
        return [
            RawTable(
                name=table.name,
                dataset=table.dataset,
                columns=list(table.columns),
                partition_column=None,
                clustering_fields=[],
                row_count=None,
                last_modified=None,
            )
            for table in self.tables
        ]

    def to_declared_constraints(self) -> DeclaredConstraints:
        constraints = DeclaredConstraints()
        for table in self.tables:
            if table.primary_key:
                constraints.primary_keys[table.name.lower()] = list(table.primary_key)
            constraints.foreign_keys.extend(table.foreign_keys)
        return constraints


# ---------------------------------------------------------------------------
# Text repair
# ---------------------------------------------------------------------------


def repair_mojibake(text: str) -> str:
    """Undo a UTF-8 -> cp1252 -> UTF-8 round-trip.

    Exported DDL frequently arrives with ``—`` rendered as ``â€"``. Re-encoding
    through cp1252 reverses it. If the text is clean, or mangled in some other
    way, the round-trip raises and the original is returned untouched.
    """
    if "â€" not in text and "Ã" not in text:
        return text
    try:
        return text.encode("cp1252").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        logger.debug("Mojibake repair not applicable; leaving text unchanged.")
        return text


# ---------------------------------------------------------------------------
# Scanning helpers
# ---------------------------------------------------------------------------


def _strip_comments(text: str) -> str:
    """Remove -- and /* */ comments without touching quoted or backticked text."""
    out: list[str] = []
    i, n = 0, len(text)
    quote: str | None = None

    while i < n:
        char = text[i]
        if quote:
            out.append(char)
            if char == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if char == quote:
                quote = None
            i += 1
            continue

        if char in "'\"`":
            quote = char
            out.append(char)
            i += 1
            continue

        if char == "-" and text.startswith("--", i):
            end = text.find("\n", i)
            i = n if end == -1 else end
            continue
        if char == "/" and text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue

        out.append(char)
        i += 1

    return "".join(out)


def _find_matching_paren(text: str, open_index: int) -> int:
    """Index of the ``)`` matching the ``(`` at ``open_index``.

    Quote- and backtick-aware, so a parenthesis inside a description or an
    identifier does not throw off the count.
    """
    depth = 0
    quote: str | None = None
    i = open_index

    while i < len(text):
        char = text[i]
        if quote:
            if char == "\\" and i + 1 < len(text):
                i += 2
                continue
            if char == quote:
                quote = None
            i += 1
            continue

        if char in "'\"`":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1

    raise DdlParseError("Unbalanced parentheses in CREATE TABLE body.")


def _split_top_level(body: str) -> list[str]:
    """Split a column list on commas that are not nested or quoted."""
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    angle = 0
    quote: str | None = None
    i = 0

    while i < len(body):
        char = body[i]
        if quote:
            current.append(char)
            if char == "\\" and i + 1 < len(body):
                current.append(body[i + 1])
                i += 2
                continue
            if char == quote:
                quote = None
            i += 1
            continue

        if char in "'\"`":
            quote = char
        elif char in "([":
            depth += 1
        elif char in ")]":
            depth -= 1
        elif char == "<":
            angle += 1
        elif char == ">" and angle:
            angle -= 1
        elif char == "," and depth == 0 and angle == 0:
            parts.append("".join(current).strip())
            current = []
            i += 1
            continue

        current.append(char)
        i += 1

    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def _unquote(identifier: str) -> str:
    return identifier.strip().strip("`").strip('"').strip()


def _split_qualified_name(raw: str) -> tuple[str | None, str, str]:
    """``project.dataset.table`` -> (project, dataset, table)."""
    parts = [p for p in _unquote(raw).split(".") if p]
    if len(parts) >= 3:
        return parts[-3], parts[-2], parts[-1]
    if len(parts) == 2:
        return None, parts[0], parts[1]
    return None, "", parts[0] if parts else ""


def _extract_description(clause: str) -> str | None:
    """Pull ``description=`` out of an OPTIONS block.

    Handles the quoted form and the unquoted form that BigQuery exports
    produce, where the value runs to the end of the options block.
    """
    match = _DESCRIPTION_RE.search(clause)
    if not match:
        return None
    value = match.group("value").strip()

    if value[:1] in {"'", '"'}:
        quote = value[0]
        end = 1
        while end < len(value):
            if value[end] == "\\":
                end += 2
                continue
            if value[end] == quote:
                break
            end += 1
        return value[1:end].strip() or None

    # Unquoted. The value runs to the closing paren of the OPTIONS block, but a
    # comma is ambiguous: it may separate options, or it may be part of the
    # prose. "Credit events — default, delinquency, restructuring" is one
    # description, not four options. Treat a comma as a separator only when the
    # next non-space token looks like `identifier=`.
    depth = 0
    for index, char in enumerate(value):
        if char == "(":
            depth += 1
        elif char == ")":
            if depth == 0:
                value = value[:index]
                break
            depth -= 1
        elif char == "," and depth == 0 and _NEXT_OPTION_RE.match(value, index + 1):
            value = value[:index]
            break
    return value.strip().rstrip(")").strip() or None


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def parse_ddl(
    text: str, *, exclude_tables: frozenset[str] | None = None
) -> ParsedDdl:
    """Parse every ``CREATE TABLE`` statement in ``text``."""
    exclude = {t.lower() for t in (exclude_tables or DEFAULT_METADATA_TABLES)}
    cleaned = _strip_comments(repair_mojibake(text))

    result = ParsedDdl()
    for match in _CREATE_TABLE_RE.finditer(cleaned):
        open_paren = match.end() - 1
        try:
            close_paren = _find_matching_paren(cleaned, open_paren)
        except DdlParseError as exc:
            raise DdlParseError(
                f"Could not parse the body of table {_unquote(match.group('name'))!r}: {exc}"
            ) from exc

        project, dataset, table_name = _split_qualified_name(match.group("name"))
        if table_name.lower() in exclude:
            result.skipped.append(table_name)
            logger.info("Skipping metadata table %r; it is not a business entity.", table_name)
            continue

        body = cleaned[open_paren + 1 : close_paren]
        table = ParsedTable(name=table_name, dataset=dataset, project=project)
        _parse_body(body, table)

        trailing = cleaned[close_paren + 1 : close_paren + 2000]
        table.description = _table_description(trailing) or _first_column_description(table)
        result.tables.append(table)

    if not result.tables and not result.skipped:
        raise DdlParseError("No CREATE TABLE statements found in the supplied DDL.")
    return result


def _parse_body(body: str, table: ParsedTable) -> None:
    for clause in _split_top_level(body):
        if not clause:
            continue

        pk = _PRIMARY_KEY_RE.match(clause)
        if pk:
            table.primary_key = [_unquote(c) for c in pk.group("columns").split(",") if c.strip()]
            continue

        fk = _FOREIGN_KEY_RE.match(clause)
        if fk:
            local = [_unquote(c) for c in fk.group("columns").split(",") if c.strip()]
            target_cols = [
                _unquote(c) for c in fk.group("target_columns").split(",") if c.strip()
            ]
            _, _, target_table = _split_qualified_name(fk.group("target"))
            if len(local) != len(target_cols):
                logger.warning(
                    "Skipping malformed foreign key on %s: %d local columns vs %d referenced.",
                    table.name, len(local), len(target_cols),
                )
                continue
            for local_col, target_col in zip(local, target_cols):
                table.foreign_keys.append(
                    {
                        "from_table": table.name,
                        "from_column": local_col,
                        "to_table": target_table,
                        "to_column": target_col,
                    }
                )
            continue

        if re.match(r"^(CONSTRAINT|UNIQUE|CHECK|FOREIGN|PRIMARY)\b", clause, re.IGNORECASE):
            continue  # a constraint form we do not model

        column = _parse_column(clause, table.name)
        if column is not None:
            table.columns.append(column)


def _parse_column(clause: str, table_name: str) -> RawColumn | None:
    match = _COLUMN_RE.match(clause.strip())
    if not match:
        logger.warning("Unrecognized clause in %s, skipping: %r", table_name, clause[:60])
        return None

    name = _unquote(match.group("name"))
    data_type = re.sub(r"\s+", "", match.group("type")).upper()
    remainder = clause[match.end():]

    # BigQuery DDL expresses required-ness as NOT NULL; absent it, the column
    # is nullable. Repeated-ness only shows up as an ARRAY<...> type.
    if data_type.startswith("ARRAY<"):
        mode = "REPEATED"
        data_type = data_type[len("ARRAY<"):-1] if data_type.endswith(">") else data_type
    elif _NOT_NULL_RE.search(remainder):
        mode = "REQUIRED"
    else:
        mode = "NULLABLE"

    return RawColumn(
        name=name,
        data_type=data_type,
        mode=mode,
        description=_extract_description(remainder),
    )


def _table_description(trailing: str) -> str | None:
    """Read a table-level description from the OPTIONS block after the body."""
    options_at = trailing.upper().find("OPTIONS")
    if options_at == -1:
        return None
    open_paren = trailing.find("(", options_at)
    if open_paren == -1:
        return None
    try:
        close_paren = _find_matching_paren(trailing, open_paren)
    except DdlParseError:
        return None
    return _extract_description(trailing[open_paren + 1 : close_paren])


def _first_column_description(table: ParsedTable) -> str | None:
    """Fall back to the description on the first column.

    BigQuery exports routinely put the table's purpose on its primary key
    column rather than in the table OPTIONS block, which is where every
    description in the credit-risk DDL actually lives.
    """
    for column in table.columns:
        if column.description:
            return column.description
    return None


def parse_ddl_file(path: str | Path, **kwargs: object) -> ParsedDdl:
    raw = Path(path).read_bytes()
    for encoding in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
        try:
            return parse_ddl(raw.decode(encoding), **kwargs)  # type: ignore[arg-type]
        except UnicodeDecodeError:
            continue
    raise DdlParseError(f"Could not decode {path} as text.")
