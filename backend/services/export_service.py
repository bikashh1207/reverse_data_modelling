"""Serialise generated models to JSON, YAML, Mermaid, and ZIP bundles.

Nothing here re-derives a model — this layer only changes representation. That
matters for trust: an export must be the same model the user reviewed on
screen, not a second computation that might disagree with it.
"""

from __future__ import annotations

import io
import json
import logging
import zipfile
from datetime import datetime, timezone
from typing import Any, Iterable, Literal, Sequence

import yaml

from models.schemas import CDM, LDM, PDM, GlossaryColumnEntry, GlossaryTerm
from services import chart_service

logger = logging.getLogger(__name__)

ExportFormat = Literal["json", "yaml", "mermaid"]

MEDIA_TYPES: dict[str, str] = {
    "json": "application/json",
    "yaml": "application/x-yaml",
    "mermaid": "text/plain; charset=utf-8",
    "zip": "application/zip",
}

FILE_EXTENSIONS: dict[str, str] = {"json": "json", "yaml": "yaml", "mermaid": "mmd"}


class UnsupportedFormat(ValueError):
    """Raised for a format outside the supported set."""


def serialize(model: PDM | LDM | CDM, format: str) -> str:
    """Render one model in the requested format."""
    if format == "json":
        return json.dumps(model.model_dump(mode="json"), indent=2, ensure_ascii=False)
    if format == "yaml":
        return to_yaml(model)
    if format == "mermaid":
        return chart_service.to_mermaid(model)
    raise UnsupportedFormat(
        f"Unsupported export format {format!r}. Expected one of: json, yaml, mermaid."
    )


def to_yaml(model: PDM | LDM | CDM) -> str:
    """YAML with field order preserved.

    ``sort_keys=False`` is deliberate. Alphabetising would put ``attributes``
    before ``name`` and scatter the key flags, making the YAML far harder to
    diff against the JSON — and diffing two generated models is a normal review
    activity, not an edge case.
    """
    return yaml.safe_dump(
        model.model_dump(mode="json"),
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=100,
    )


def filename_for(model_name: str, format: str) -> str:
    return f"{model_name}.{FILE_EXTENSIONS.get(format, format)}"


# ---------------------------------------------------------------------------
# Bundles
# ---------------------------------------------------------------------------


def build_bundle(
    models: dict[str, PDM | LDM | CDM],
    *,
    format: str = "json",
    glossary_terms: Sequence[GlossaryTerm] = (),
    glossary_columns: Sequence[GlossaryColumnEntry] = (),
    include_diagrams: bool = True,
    profile: dict[str, Any] | None = None,
) -> bytes:
    """Build a ZIP of every generated artifact.

    Assembled in memory: the whole bundle is a few hundred KB, so streaming to
    a temp file would add failure modes without buying anything.
    """
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, model in models.items():
            archive.writestr(filename_for(name, format), serialize(model, format))

            if include_diagrams:
                try:
                    archive.writestr(
                        f"diagrams/{name}.svg",
                        chart_service.render(model, glossary_columns=glossary_columns),
                    )
                except Exception as exc:  # noqa: BLE001 - a diagram is a bonus, not the payload
                    logger.warning("Could not render the %s diagram for the bundle: %s", name, exc)

        if glossary_columns:
            archive.writestr("glossary/glossary_columns.csv", glossary_to_csv(glossary_columns))
        if glossary_terms:
            archive.writestr(
                "glossary/glossary_terms.json",
                json.dumps(
                    [t.model_dump(mode="json") for t in glossary_terms], indent=2, ensure_ascii=False
                ),
            )
        if profile:
            archive.writestr("profile.json", json.dumps(profile, indent=2, ensure_ascii=False))

        archive.writestr("MANIFEST.txt", _manifest(models, format, glossary_columns, profile))

    return buffer.getvalue()


def glossary_to_csv(entries: Iterable[GlossaryColumnEntry]) -> str:
    """Write the glossary back out in the `data_glossary` table's column order.

    Round-tripping matters here: the point of matching that layout is that the
    exported file can be loaded straight back into the warehouse.
    """
    import csv

    columns = [
        "table_name", "physical_column", "data_type", "is_nullable", "business_entity",
        "business_term", "regulatory_tag", "confidence", "source_of_definition",
        "definition", "open_question",
    ]
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for entry in entries:
        payload = entry.model_dump(mode="json")
        writer.writerow({c: payload.get(c, "") for c in columns})
    return output.getvalue()


def _manifest(
    models: dict[str, Any],
    format: str,
    glossary_columns: Sequence[GlossaryColumnEntry],
    profile: dict[str, Any] | None,
) -> str:
    lines = [
        "Reverse Data Modelling — export bundle",
        f"Generated: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"Model format: {format}",
        "",
        "Contents:",
    ]
    for name, model in models.items():
        count = len(getattr(model, "entities", None) or getattr(model, "concepts", []))
        noun = "concepts" if name == "cdm" else "entities"
        lines.append(
            f"  {filename_for(name, format):<16} {count} {noun}, "
            f"{len(model.relationships)} relationships"
        )
    if glossary_columns:
        questions = sum(1 for c in glossary_columns if c.open_question)
        lines.append(
            f"  glossary/        {len(glossary_columns)} rows, {questions} open questions"
        )
    if profile:
        lines.append(f"  profile.json     {len(profile.get('findings', []))} findings")
    return "\n".join(lines) + "\n"
