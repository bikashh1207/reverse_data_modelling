#!/usr/bin/env python3
"""Generate the credit-risk data glossary CSV.

Structure comes from parsing the DDL; meaning comes from the curated
definitions module. Joining them at build time means the glossary cannot
silently drift from the schema — if a column is added to the DDL and nobody
writes a definition for it, this script fails rather than shipping a glossary
with a hole in it.

Output columns match the ``data_glossary`` table in the DDL exactly, so the
result can be loaded straight back into the warehouse.

    python scripts/build_glossary.py
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND = REPO_ROOT / "backend"
sys.path.insert(0, str(BACKEND))

from services.ddl_parser import parse_ddl_file  # noqa: E402
from services.inference import is_audit_column  # noqa: E402

# Column order of the `data_glossary` table in the supplied DDL.
GLOSSARY_COLUMNS = [
    "table_name",
    "physical_column",
    "data_type",
    "is_nullable",
    "business_entity",
    "business_term",
    "regulatory_tag",
    "confidence",
    "source_of_definition",
    "definition",
    "open_question",
]


def load_definitions(path: Path):
    """Import the curated definitions module from an explicit file path."""
    spec = importlib.util.spec_from_file_location("credit_risk_definitions", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"Could not load definitions from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def titleize(column: str) -> str:
    return " ".join(part.capitalize() for part in column.split("_"))


def build_rows(ddl_path: Path, definitions_path: Path) -> tuple[list[dict[str, str]], list[str]]:
    parsed = parse_ddl_file(ddl_path)
    defs = load_definitions(definitions_path)

    rows: list[dict[str, str]] = []
    missing: list[str] = []

    for table in sorted(parsed.tables, key=lambda t: t.name):
        entity, domain, entity_definition = defs.ENTITIES.get(
            table.name, (titleize(table.name), "Unclassified", "")
        )
        table_defs = defs.COLUMNS.get(table.name, {})
        primary_key = {c.lower() for c in table.primary_key}

        for column in table.columns:
            key = column.name.lower()
            meaning = table_defs.get(key) or defs.COMMON.get(key)

            if meaning is None:
                # Audit columns are boilerplate and covered by COMMON; anything
                # else without a definition is a genuine gap worth failing on.
                missing.append(f"{table.name}.{column.name}")
                continue

            # A primary key is never nullable, whatever the curated entry says.
            is_nullable = "NO" if key in primary_key else meaning.nullable

            rows.append(
                {
                    "table_name": table.name,
                    "physical_column": column.name,
                    "data_type": column.data_type,
                    "is_nullable": is_nullable,
                    "business_entity": entity,
                    "business_term": meaning.term,
                    "regulatory_tag": meaning.tag,
                    "confidence": meaning.confidence,
                    "source_of_definition": meaning.source,
                    "definition": _normalize(meaning.definition),
                    "open_question": _normalize(meaning.open_question),
                }
            )

        # One row per table describing the entity itself, so the glossary is a
        # complete artefact rather than only a column dictionary.
        rows.append(
            {
                "table_name": table.name,
                "physical_column": "",
                "data_type": "",
                "is_nullable": "",
                "business_entity": entity,
                "business_term": entity,
                "regulatory_tag": domain,
                "confidence": "High",
                "source_of_definition": (
                    "DDL description" if table.description else "Curated definition"
                ),
                "definition": _normalize(entity_definition or table.description or ""),
                "open_question": "",
            }
        )

    rows.sort(key=lambda r: (r["table_name"], r["physical_column"] == "", r["physical_column"]))
    return rows, missing


def _normalize(text: str) -> str:
    """Collapse the wrapped source strings back into single-line prose."""
    return " ".join(text.split())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ddl", type=Path, default=BACKEND / "data" / "ddl" / "credit_risk.sql")
    parser.add_argument(
        "--definitions",
        type=Path,
        default=BACKEND / "data" / "glossary" / "credit_risk_definitions.py",
    )
    parser.add_argument(
        "--out", type=Path, default=BACKEND / "data" / "glossary" / "credit_risk_glossary.csv"
    )
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.ddl = args.ddl.resolve()
    args.definitions = args.definitions.resolve()


    rows, missing = build_rows(args.ddl, args.definitions)

    if missing:
        print(f"ERROR: {len(missing)} column(s) in the DDL have no definition:", file=sys.stderr)
        for name in missing:
            print(f"  - {name}", file=sys.stderr)
        return 1

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=GLOSSARY_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    column_rows = [r for r in rows if r["physical_column"]]
    entity_rows = [r for r in rows if not r["physical_column"]]
    questions = [r for r in rows if r["open_question"]]
    by_confidence: dict[str, int] = {}
    for row in column_rows:
        by_confidence[row["confidence"]] = by_confidence.get(row["confidence"], 0) + 1

    print(f"Wrote {args.out.relative_to(REPO_ROOT)}")
    print(f"  {len(column_rows)} column definitions across {len(entity_rows)} entities")
    print(f"  confidence: {dict(sorted(by_confidence.items()))}")
    print(f"  {len(questions)} open questions raised for the data steward")
    tagged = sum(1 for r in column_rows if r["regulatory_tag"])
    print(f"  {tagged}/{len(column_rows)} columns carry a regulatory tag")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
