"""Business glossary ingestion and management."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status

from dependencies import SessionIdDep
from models.schemas import (
    GlossaryColumnEntry,
    GlossaryManualRequest,
    GlossaryTerm,
    GlossaryUploadResponse,
    GlossaryView,
)
from services import glossary_service
from services.glossary_service import GlossaryParseError
from services.session_store import store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/glossary", tags=["glossary"])

MAX_GLOSSARY_BYTES = 16 * 1024 * 1024


def _load_columns(session_id: str) -> list[GlossaryColumnEntry]:
    payload = store.load_model(session_id, "glossary_columns")
    if not payload:
        return []
    return [GlossaryColumnEntry.model_validate(row) for row in payload.get("columns", [])]


def _save_columns(session_id: str, entries: list[GlossaryColumnEntry]) -> None:
    store.save_model(
        session_id, "glossary_columns", {"columns": [e.model_dump(mode="json") for e in entries]}
    )


@router.post("/upload", response_model=GlossaryUploadResponse)
async def upload_glossary(
    session_id: SessionIdDep,
    file: UploadFile = File(...),
    column_mapping: str | None = Form(
        default=None,
        description='JSON object mapping canonical fields to file headers, e.g. {"term": "Concept"}.',
    ),
    replace: bool = Form(default=True),
) -> GlossaryUploadResponse:
    """Ingest a CSV, Excel, or JSON glossary.

    The shape (column-level or term-level) is detected from the headers, so the
    caller does not have to declare it. A column-level upload is additionally
    rolled up into business terms, so one file populates both views.
    """
    content = await file.read()
    if not content:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The uploaded file is empty.")
    if len(content) > MAX_GLOSSARY_BYTES:
        raise HTTPException(413, "Glossary file exceeds the 16 MB limit.")

    mapping: dict[str, str] | None = None
    if column_mapping:
        try:
            parsed = json.loads(column_mapping)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, f"column_mapping is not valid JSON: {exc}"
            ) from exc
        if not isinstance(parsed, dict):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "column_mapping must be an object.")
        mapping = {str(k): str(v) for k, v in parsed.items()}

    try:
        shape, columns, terms, warnings = glossary_service.ingest(content, file.filename, mapping)
    except GlossaryParseError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    if replace:
        store.replace_glossary(session_id, [t.model_dump(mode="json") for t in terms])
        _save_columns(session_id, columns)
    else:
        store.upsert_glossary(session_id, [t.model_dump(mode="json") for t in terms])
        merged = {
            (e.table_name.casefold(), e.physical_column.casefold()): e
            for e in _load_columns(session_id)
        }
        merged.update({(e.table_name.casefold(), e.physical_column.casefold()): e for e in columns})
        _save_columns(session_id, list(merged.values()))

    logger.info(
        "Glossary ingested for session %s: shape=%s, %d columns, %d terms, %d warnings",
        session_id[:8], shape, len(columns), len(terms), len(warnings),
    )

    return GlossaryUploadResponse(
        shape=shape,
        rows_read=len(columns) or len(terms),
        terms_stored=store.glossary_count(session_id),
        columns_stored=len(_load_columns(session_id)),
        entities_covered=sorted({t.term for t in terms}),
        warnings=warnings,
    )


@router.post("/manual", response_model=GlossaryUploadResponse)
async def manual_glossary(
    session_id: SessionIdDep, request: GlossaryManualRequest
) -> GlossaryUploadResponse:
    """Add or replace glossary content from a structured payload.

    Serves both the UI's manual-entry form and programmatic API push. Column
    entries supplied without terms are rolled up automatically, so a caller
    never has to send the same information twice.
    """
    terms = list(request.terms)
    if request.columns and not terms:
        terms = glossary_service.rollup_to_terms(request.columns)

    if not terms and not request.columns:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Provide at least one term or column entry."
        )

    payload = [t.model_dump(mode="json") for t in terms]
    if request.replace:
        store.replace_glossary(session_id, payload)
        if request.columns:
            _save_columns(session_id, list(request.columns))
    else:
        store.upsert_glossary(session_id, payload)
        if request.columns:
            merged = {
                (e.table_name.casefold(), e.physical_column.casefold()): e
                for e in _load_columns(session_id)
            }
            merged.update(
                {(e.table_name.casefold(), e.physical_column.casefold()): e for e in request.columns}
            )
            _save_columns(session_id, list(merged.values()))

    return GlossaryUploadResponse(
        shape="column" if request.columns else "term",
        rows_read=len(request.columns) or len(terms),
        terms_stored=store.glossary_count(session_id),
        columns_stored=len(_load_columns(session_id)),
        entities_covered=sorted({t.term for t in terms}),
        warnings=[],
    )


@router.get("", response_model=GlossaryView)
async def get_glossary(
    session_id: SessionIdDep, domain: str | None = None, search: str | None = None
) -> GlossaryView:
    """Return the stored glossary, optionally filtered."""
    terms = [GlossaryTerm.model_validate(row) for row in store.load_glossary(session_id)]
    columns = _load_columns(session_id)

    if domain:
        needle = domain.casefold()
        terms = [t for t in terms if needle in (t.domain or "").casefold()]
        entities = {t.term.casefold() for t in terms}
        columns = [c for c in columns if c.business_entity.casefold() in entities]

    if search:
        needle = search.casefold()
        terms = [
            t
            for t in terms
            if needle in t.term.casefold()
            or needle in (t.definition or "").casefold()
            or any(needle in s.casefold() for s in t.synonyms)
        ]
        columns = [
            c
            for c in columns
            if needle in c.physical_column.casefold()
            or needle in c.business_term.casefold()
            or needle in c.definition.casefold()
        ]

    return GlossaryView(
        terms=terms,
        columns=columns,
        open_questions=[c for c in columns if c.open_question],
    )


@router.delete("/{term}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_term(session_id: SessionIdDep, term: str) -> None:
    if not store.delete_glossary_term(session_id, term):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No glossary term named {term!r}.")
