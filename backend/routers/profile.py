"""Data profiling endpoints — check what the schema only claims.

Profiling is a separate, opt-in call rather than part of PDM generation. Every
other stage of this tool reads metadata only; this one reads rows, which on
BigQuery costs money. ``GET /api/profile/estimate`` exists so the caller can see
that cost before agreeing to it.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, status

from config import settings
from dependencies import SessionDep, SessionIdDep
from models.schemas import (
    PDM,
    GlossaryColumnEntry,
    ProfileEstimate,
    ProfileReport,
    ProfileRequest,
    Severity,
)
from services import profiler as profiler_service
from services.profiler import (
    BigQueryProfiler,
    CsvProfiler,
    DataProfiler,
    ProfilingUnavailable,
)
from services.session_store import SessionContext, store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/profile", tags=["profile"])


def _load_pdm(session_id: str) -> PDM:
    payload = store.load_model(session_id, "pdm")
    if payload is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No PDM has been generated for this session yet. There is nothing to profile "
            "against. Call POST /api/pdm/generate first.",
        )
    return PDM.model_validate(payload)


def _resolve_csv_directory(requested: str | None, pdm: PDM | None = None) -> Path:
    """Resolve a CSV directory, refusing anything outside the data directory."""
    root = settings.data_dir.resolve()
    if not requested:
        if pdm and pdm.entities:
            # Check subdirectories inside demo_data_dir for a matching dataset CSV folder
            if settings.demo_data_dir.is_dir():
                for sub_dir in settings.demo_data_dir.iterdir():
                    if sub_dir.is_dir():
                        matches = sum(1 for e in pdm.entities if (sub_dir / f"{e.name}.csv").exists())
                        if matches >= max(1, len(pdm.entities) // 2):
                            return sub_dir
        return settings.demo_data_dir

    asked = Path(requested)
    candidate = (asked if asked.is_absolute() else root / asked).resolve()
    if candidate != root and root not in candidate.parents:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"csv_directory must be inside {root}.",
        )
    return candidate


def _build_profiler(
    session: SessionContext, request: ProfileRequest, pdm: PDM
) -> DataProfiler:
    """Pick the profiler that matches how this session was opened.

    A BigQuery session profiles the warehouse. A DDL session has no warehouse
    to read, so it falls back to CSVs on disk — which is what makes the whole
    pipeline demonstrable offline.
    """
    if request.csv_directory or session.bq_client is None:
        directory = _resolve_csv_directory(request.csv_directory, pdm=pdm)
        try:
            return CsvProfiler(directory)
        except ProfilingUnavailable as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    return BigQueryProfiler(
        session.bq_client,
        request.project_id or pdm.project_id,
        request.dataset_id or pdm.dataset_id,
    )



@router.post("/run", response_model=ProfileReport)
def run_profile(
    session: SessionDep,
    session_id: SessionIdDep,
    request: ProfileRequest = Body(default_factory=ProfileRequest),
) -> ProfileReport:
    """Profile the data behind the stored PDM and keep the report.

    Declared ``def`` rather than ``async def`` on purpose: pandas and the
    BigQuery client both block, so FastAPI should hand this to a worker thread
    instead of stalling the event loop for the length of the run.
    """
    pdm = _load_pdm(session_id)
    profiler = _build_profiler(session, request, pdm)

    try:
        report = profiler.profile(pdm, sample_size=request.sample_size)
    except ProfilingUnavailable as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    # Documentation versus data. The data wins, and the disagreement is itself
    # a finding worth reporting.
    payload = store.load_model(session_id, "glossary_columns") or {}
    glossary_columns = [
        GlossaryColumnEntry.model_validate(row) for row in payload.get("columns", [])
    ]
    if glossary_columns:
        report.findings.extend(
            profiler_service.reconcile_with_glossary(report, glossary_columns)
        )
        order = [s.value for s in (Severity.ERROR, Severity.WARNING, Severity.INFO)]
        report.findings.sort(key=lambda f: (order.index(f.severity.value), f.target))

    store.save_model(session_id, "profile", report.model_dump(mode="json"))

    if request.apply_to_pdm:
        # Stored separately from the report: the PDM stays a description of
        # structure, and the annotated copy is what the chart layer consumes.
        store.save_model(
            session_id,
            "pdm",
            profiler_service.apply_profile(pdm, report).model_dump(mode="json"),
        )

    errors = sum(1 for f in report.findings if f.severity is Severity.ERROR)
    logger.info(
        "Profiled %s for session %s: %d rows across %d tables, %d findings (%d errors)",
        report.source,
        session_id[:8],
        sum(report.row_counts.values()),
        len(report.row_counts),
        len(report.findings),
        errors,
    )
    return report


@router.post("/estimate", response_model=ProfileEstimate)
def estimate_profile(
    session: SessionDep,
    session_id: SessionIdDep,
    request: ProfileRequest = Body(default_factory=ProfileRequest),
) -> ProfileEstimate:
    """Report what a profiling run would scan, without running it."""
    pdm = _load_pdm(session_id)
    profiler = _build_profiler(session, request, pdm)
    return profiler.estimate(pdm)


@router.get("", response_model=ProfileReport)
async def get_profile(session_id: SessionIdDep) -> ProfileReport:
    """Return the profile generated earlier in this session."""
    payload = store.load_model(session_id, "profile")
    if payload is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No profile has been run for this session yet. Call POST /api/profile/run first.",
        )
    return ProfileReport.model_validate(payload)
