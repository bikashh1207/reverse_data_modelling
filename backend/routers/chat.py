"""Chat API endpoints — interactive AI Model Assistant."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Body, HTTPException, status
from pydantic import BaseModel, Field

from dependencies import SessionDep, SessionIdDep
from models.schemas import PDM, ProfileReport
from services import chat_service
from services.session_store import store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatMessage(BaseModel):
    role: str = Field(..., description="Role: 'user' or 'assistant'")
    content: str = Field(..., description="Message text content")


class ChatRequest(BaseModel):
    message: str = Field(..., description="User question prompt")
    history: list[ChatMessage] = Field(default_factory=list, description="Recent message history")


class ChatResponse(BaseModel):
    reply: str = Field(..., description="Assistant answer prose in markdown")


@router.post("", response_model=ChatResponse)
def ask_chat(
    session: SessionDep,
    session_id: SessionIdDep,
    request: ChatRequest = Body(...),
) -> ChatResponse:
    """Answer a user question about session models using Claude or rule fallback."""
    pdm_payload = store.load_model(session_id, "pdm")
    ldm_payload = store.load_model(session_id, "ldm")
    cdm_payload = store.load_model(session_id, "cdm")
    glossary_payload = store.load_glossary(session_id)
    profile_payload = store.load_model(session_id, "profile")

    pdm = PDM.model_validate(pdm_payload) if pdm_payload else None
    profile = ProfileReport.model_validate(profile_payload) if profile_payload else None

    reply = chat_service.answer_model_question(
        session_id=session_id,
        user_message=request.message,
        pdm=pdm,
        ldm=ldm_payload,
        cdm=cdm_payload,
        glossary=glossary_payload,
        profile=profile,
        history=[m.model_dump() for m in request.history],
    )

    return ChatResponse(reply=reply)
