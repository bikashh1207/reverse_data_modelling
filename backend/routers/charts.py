"""ER diagram rendering endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Response, status

from dependencies import SessionIdDep
from models.schemas import CDM, LDM, PDM, GlossaryColumnEntry, ProfileReport
from services import chart_service, render_service
from services.render_service import RenderUnavailable
from services.session_store import store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/charts", tags=["charts"])

_MODELS: dict[str, type | None] = {"pdm": PDM, "ldm": LDM, "cdm": CDM, "odm": None}

_MEDIA_TYPES = {
    "svg": "image/svg+xml",
    "png": "image/png",
    "pdf": "application/pdf",
    "mermaid": "text/plain; charset=utf-8",
}


def _load(session_id: str, model: str):
    if model not in _MODELS:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"Unknown model {model!r}. Expected one of: {', '.join(_MODELS)}.",
        )
    payload = store.load_model(session_id, model)  # type: ignore[arg-type]
    if payload is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No {model.upper()} generated for this session yet.",
        )
    model_cls = _MODELS[model]
    if model_cls is None:
        return payload
    return model_cls.model_validate(payload)


def _glossary_columns(session_id: str) -> list[GlossaryColumnEntry]:
    payload = store.load_model(session_id, "glossary_columns") or {}
    return [GlossaryColumnEntry.model_validate(row) for row in payload.get("columns", [])]


def _profile(session_id: str) -> ProfileReport | None:
    payload = store.load_model(session_id, "profile")
    return ProfileReport.model_validate(payload) if payload else None


# Deliberately a sync endpoint. Rasterising drives Playwright's synchronous
# API, which refuses to run inside a live asyncio loop; declaring the handler
# `def` lets FastAPI dispatch it to a worker thread where that is legal.
@router.get("/{model}")
def get_chart(
    session_id: SessionIdDep,
    model: str,
    format: str = Query(default="svg", pattern="^(svg|png|pdf|mermaid)$"),
    scale: float = Query(default=2.0, ge=1.0, le=4.0),
    download: bool = Query(default=False),
) -> Response:
    """Render one model as SVG, PNG, PDF, or Mermaid source."""
    obj = _load(session_id, model)

    if format == "mermaid":
        return Response(chart_service.to_mermaid(obj), media_type=_MEDIA_TYPES["mermaid"])

    # The glossary carries optionality, which the physical schema does not, so
    # it has to reach the renderer for cardinality markers to be correct — and
    # a profile, where one has been run, outranks it.
    svg = chart_service.render(
        obj,
        glossary_columns=_glossary_columns(session_id),
        profile=_profile(session_id),
    )

    if format == "svg":
        content: bytes | str = svg
    else:
        try:
            content = (
                render_service.svg_to_png(svg, scale=scale)
                if format == "png"
                else render_service.svg_to_pdf(svg)
            )
        except RenderUnavailable as exc:
            # The SVG is always available, so point at it rather than failing blank.
            raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, str(exc)) from exc

    headers = {}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="{model}.{format}"'
    return Response(content, media_type=_MEDIA_TYPES[format], headers=headers)


@router.get("/{model}/mermaid", response_class=Response)
async def get_mermaid(session_id: SessionIdDep, model: str) -> Response:
    """Mermaid `erDiagram` source, for embedding in Markdown or docs."""
    return Response(
        chart_service.to_mermaid(_load(session_id, model)), media_type=_MEDIA_TYPES["mermaid"]
    )
