"""Reverse Data Modeling Tool — FastAPI entry point.

Pipeline: BigQuery -> PDM (deterministic) -> LDM (Claude) -> CDM (Claude).
Phase 1 implements the connection and PDM stages.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from dependencies import SESSION_HEADER
from routers import chat, charts, connection, export, glossary, models, ontology, pdm, profile
from security import install_log_redaction
from services.session_store import store


def configure_logging() -> None:
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(settings.log_dir / "app.log", encoding="utf-8"),
        ],
    )
    # Attach the secret scrubber only after handlers exist, so it sits on the
    # path every record actually takes.
    install_log_redaction()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    store.init_db()
    logging.getLogger(__name__).info(
        "Reverse Data Modeler ready (model=%s, session TTL=%ss)",
        settings.claude_model,
        settings.session_ttl_seconds,
    )
    yield
    # Evict every in-memory credential set on the way out rather than waiting
    # for the process teardown to do it implicitly.
    store.sweep_expired()


app = FastAPI(
    title="Reverse Data Modeling Tool",
    description=(
        "Generates Physical, Logical, and Conceptual data models from a BigQuery "
        "dataset and a business glossary."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*", SESSION_HEADER],
)

app.include_router(connection.router)
app.include_router(glossary.router)
app.include_router(pdm.router)
app.include_router(models.router)
app.include_router(charts.router)
app.include_router(profile.router)
app.include_router(export.router)
app.include_router(chat.router)
app.include_router(ontology.router)


@app.get("/api/health", tags=["meta"])
async def health() -> dict[str, object]:
    return {
        "status": "ok",
        "claude_model": settings.claude_model,
        "claude_configured": bool(settings.anthropic_api_key),
    }
