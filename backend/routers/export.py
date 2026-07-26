"""Export endpoints: per-model serialisation, ZIP bundles, and PDF rendering."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Body, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from dependencies import SessionIdDep
from models.schemas import CDM, LDM, PDM, GlossaryColumnEntry, GlossaryTerm
from services import export_service, render_service
from services.export_service import MEDIA_TYPES, UnsupportedFormat
from services.render_service import RenderUnavailable
from services.session_store import store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/export", tags=["export"])

_MODEL_TYPES: dict[str, type] = {"pdm": PDM, "ldm": LDM, "cdm": CDM}

# A rendered diagram from the browser. Generous, because a large SVG with
# inlined fonts is legitimately big.
MAX_PDF_PAYLOAD = 20 * 1024 * 1024


class PdfRequest(BaseModel):
    html: str | None = Field(default=None, description="Rendered HTML to print.")
    svg: str | None = Field(default=None, description="Rendered SVG; wrapped in HTML for you.")
    title: str = Field(default="Data Model", description="Used for the download filename.")
    landscape: bool = True


def _load_model(session_id: str, name: str):
    if name not in _MODEL_TYPES:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"Unknown model {name!r}. Expected one of: {', '.join(_MODEL_TYPES)}.",
        )
    payload = store.load_model(session_id, name)  # type: ignore[arg-type]
    if payload is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No {name.upper()} generated for this session yet.",
        )
    return _MODEL_TYPES[name].model_validate(payload)


def _load_glossary(session_id: str) -> tuple[list[GlossaryTerm], list[GlossaryColumnEntry]]:
    terms = [GlossaryTerm.model_validate(row) for row in store.load_glossary(session_id)]
    payload = store.load_model(session_id, "glossary_columns") or {}
    columns = [GlossaryColumnEntry.model_validate(row) for row in payload.get("columns", [])]
    return terms, columns


@router.get("/all")
def export_all(
    session_id: SessionIdDep,
    format: str = Query(default="json", pattern="^(json|yaml|mermaid)$"),
    include_diagrams: bool = Query(default=True),
) -> Response:
    """ZIP every generated model, plus the glossary, diagrams, and profile.

    Declared before `/{model}` so the literal path wins over the parameter —
    otherwise "all" would be read as a model name and 404.
    """
    models: dict[str, PDM | LDM | CDM] = {}
    for name, model_type in _MODEL_TYPES.items():
        payload = store.load_model(session_id, name)  # type: ignore[arg-type]
        if payload is not None:
            models[name] = model_type.model_validate(payload)

    if not models:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Nothing to export yet. Generate at least a PDM first.",
        )

    terms, columns = _load_glossary(session_id)
    content = export_service.build_bundle(
        models,
        format=format,
        glossary_terms=terms,
        glossary_columns=columns,
        include_diagrams=include_diagrams,
        profile=store.load_model(session_id, "profile"),
    )
    logger.info(
        "Bundled %d model(s) as %s for session %s (%d bytes)",
        len(models), format, session_id[:8], len(content),
    )
    return Response(
        content,
        media_type=MEDIA_TYPES["zip"],
        headers={"Content-Disposition": 'attachment; filename="data_models.zip"'},
    )


@router.post("/pdf")
def export_pdf(session_id: SessionIdDep, request: PdfRequest = Body(...)) -> Response:
    """Render markup supplied by the frontend to PDF.

    The frontend sends what it has already drawn, so the PDF matches what the
    user is looking at rather than a server-side re-render that could differ in
    layout, fonts, or theme.
    """
    markup = request.html or request.svg
    if not markup:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Provide either `html` or `svg`.")
    if len(markup) > MAX_PDF_PAYLOAD:
        raise HTTPException(413, f"Payload exceeds {MAX_PDF_PAYLOAD // (1024 * 1024)} MB.")

    if request.html:
        document = request.html
    else:
        document = (
            "<!doctype html><html><head><meta charset='utf-8'>"
            "<style>html,body{margin:0;padding:0;background:#fff}svg{display:block}</style>"
            f"</head><body>{request.svg}</body></html>"
        )

    try:
        content = render_service.html_to_pdf(document)
    except RenderUnavailable as exc:
        # The client can still produce a PDF itself with jsPDF, so say so
        # rather than leaving it with a bare 500.
        raise HTTPException(
            status.HTTP_501_NOT_IMPLEMENTED,
            f"{exc} Fall back to client-side rendering (html2canvas + jsPDF).",
        ) from exc

    safe_title = "".join(c if c.isalnum() or c in "-_" else "_" for c in request.title) or "model"
    return Response(
        content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_title}.pdf"'},
    )


@router.get("/{model}")
def export_model(
    session_id: SessionIdDep,
    model: str,
    format: str = Query(default="json", pattern="^(json|yaml|mermaid)$"),
    download: bool = Query(default=False),
) -> Response:
    """Serialise one model as JSON, YAML, or Mermaid."""
    obj = _load_model(session_id, model)
    try:
        content = export_service.serialize(obj, format)
    except UnsupportedFormat as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    headers = {}
    if download:
        headers["Content-Disposition"] = (
            f'attachment; filename="{export_service.filename_for(model, format)}"'
        )
    return Response(content, media_type=MEDIA_TYPES[format], headers=headers)
