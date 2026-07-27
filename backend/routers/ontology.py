"""Ontology API endpoints — Knowledge Graph & OWL/RDF Data Model."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import PlainTextResponse

from dependencies import SessionDep, SessionIdDep
from models.schemas import PDM
from services import ontology_service
from services.session_store import store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ontology", tags=["ontology"])


def _load_pdm(session_id: str) -> PDM:
    payload = store.load_model(session_id, "pdm")
    if payload is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No PDM has been generated for this session yet. Call POST /api/pdm/generate first.",
        )
    return PDM.model_validate(payload)


@router.post("/generate", response_model=dict[str, Any])
def generate_ontology(session: SessionDep, session_id: SessionIdDep) -> dict[str, Any]:
    """Generate the Ontology Data Model (ODM) Knowledge Graph."""
    pdm = _load_pdm(session_id)
    ldm_payload = store.load_model(session_id, "ldm")
    cdm_payload = store.load_model(session_id, "cdm")

    odm = ontology_service.build_ontology(pdm, ldm_payload, cdm_payload)
    store.save_model(session_id, "odm", odm)
    return odm


@router.get("", response_model=dict[str, Any])
def get_ontology(session: SessionDep, session_id: SessionIdDep) -> dict[str, Any]:
    """Get stored Ontology Data Model (ODM) payload."""
    payload = store.load_model(session_id, "odm")
    if payload is None:
        return generate_ontology(session, session_id)
    return payload


@router.get("/turtle", response_class=PlainTextResponse)
def export_turtle(session: SessionDep, session_id: SessionIdDep) -> str:
    """Export Ontology in W3C RDF Turtle (.ttl) syntax."""
    payload = get_ontology(session, session_id)
    return payload.get("turtle", "")
