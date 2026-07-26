"""Logical and Conceptual model generation.

Both stages pick their generator at request time: Claude when an API key is
configured, the deterministic rules engine otherwise. The two produce the same
validated Pydantic object, so nothing downstream needs to know which ran — and
the response reports which one did, because a reader comparing two models is
entitled to know whether they are looking at inference or at rules.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, status

from dependencies import SessionIdDep
from models.schemas import (
    CDM,
    LDM,
    GlossaryColumnEntry,
    GlossaryTerm,
    PDM,
)
from services import claude_service, model_rules
from services.session_store import store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["models"])


def _require_pdm(session_id: str) -> PDM:
    payload = store.load_model(session_id, "pdm")
    if payload is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No PDM for this session. Call POST /api/pdm/generate first — the logical "
            "model is derived from it.",
        )
    return PDM.model_validate(payload)


def _load_glossary(session_id: str) -> tuple[list[GlossaryTerm], list[GlossaryColumnEntry]]:
    terms = [GlossaryTerm.model_validate(row) for row in store.load_glossary(session_id)]
    payload = store.load_model(session_id, "glossary_columns") or {}
    columns = [GlossaryColumnEntry.model_validate(row) for row in payload.get("columns", [])]
    return terms, columns


def _use_claude(requested: bool | None) -> bool:
    """Resolve the generator: explicit request wins, else availability."""
    if requested is True:
        if not claude_service.is_configured():
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "use_claude=true was requested but ANTHROPIC_API_KEY is not configured.",
            )
        return True
    if requested is False:
        return False
    return claude_service.is_configured()


@router.post("/ldm/generate", response_model=LDM)
async def generate_ldm(
    session_id: SessionIdDep,
    use_claude: bool | None = Query(
        default=None,
        description="Force the generator. Defaults to Claude when an API key is configured.",
    ),
) -> LDM:
    pdm = _require_pdm(session_id)
    terms, columns = _load_glossary(session_id)

    if not terms:
        logger.warning(
            "Session %s has no glossary; the LDM will carry physical names and no "
            "business definitions.", session_id[:8],
        )

    if _use_claude(use_claude):
        try:
            ldm = claude_service.generate_ldm(pdm, terms, columns)
            generator = "claude"
        except (claude_service.ClaudeUnavailable, ValueError) as exc:
            # A malformed response after a retry is a real failure, but it is
            # not a reason to leave the user with nothing when a deterministic
            # path exists.
            logger.error("Claude LDM generation failed (%s); falling back to rules.", exc)
            ldm = model_rules.build_ldm(pdm, columns, terms)
            generator = "rules (Claude failed)"
    else:
        ldm = model_rules.build_ldm(pdm, columns, terms)
        generator = "rules"

    store.save_model(session_id, "ldm", ldm.model_dump(mode="json"))
    logger.info(
        "LDM generated via %s: %d entities, %d relationships",
        generator, len(ldm.entities), len(ldm.relationships),
    )
    return ldm


@router.get("/ldm", response_model=LDM)
async def get_ldm(session_id: SessionIdDep) -> LDM:
    payload = store.load_model(session_id, "ldm")
    if payload is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No LDM generated for this session yet.")
    return LDM.model_validate(payload)


@router.post("/cdm/generate", response_model=CDM)
async def generate_cdm(
    session_id: SessionIdDep, use_claude: bool | None = Query(default=None)
) -> CDM:
    payload = store.load_model(session_id, "ldm")
    if payload is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No LDM for this session. Call POST /api/ldm/generate first — the conceptual "
            "model is abstracted from it.",
        )
    ldm = LDM.model_validate(payload)
    terms, _ = _load_glossary(session_id)

    if _use_claude(use_claude):
        try:
            cdm = claude_service.generate_cdm(ldm, terms)
            generator = "claude"
        except (claude_service.ClaudeUnavailable, ValueError) as exc:
            logger.error("Claude CDM generation failed (%s); falling back to rules.", exc)
            cdm = model_rules.build_cdm(ldm, terms)
            generator = "rules (Claude failed)"
    else:
        cdm = model_rules.build_cdm(ldm, terms)
        generator = "rules"

    store.save_model(session_id, "cdm", cdm.model_dump(mode="json"))
    logger.info(
        "CDM generated via %s: %d concepts, %d relationships",
        generator, len(cdm.concepts), len(cdm.relationships),
    )
    return cdm


@router.get("/cdm", response_model=CDM)
async def get_cdm(session_id: SessionIdDep) -> CDM:
    payload = store.load_model(session_id, "cdm")
    if payload is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No CDM generated for this session yet.")
    return CDM.model_validate(payload)
