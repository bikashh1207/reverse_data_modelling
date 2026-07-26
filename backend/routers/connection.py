"""BigQuery authentication and schema discovery endpoints."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, File, HTTPException, Response, UploadFile, status

from dependencies import SESSION_COOKIE, SessionDep, SessionIdDep
from models.schemas import (
    ConnectResponse,
    DatasetInfo,
    ProjectInfo,
    SessionStatus,
    TableInfo,
)
from security import InvalidServiceAccount, validate_service_account_info
from services import bigquery_service
from services.bigquery_service import BigQueryConnectionError
from services.ddl_parser import DdlParseError, parse_ddl
from services.schema_source import BigQuerySchemaSource, DdlSchemaSource
from services.session_store import store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["connection"])

# A service-account key is a small JSON file. Anything much larger is either a
# mistake or an attempt to exhaust memory before we ever parse it.
MAX_KEY_BYTES = 64 * 1024

# A DDL script can legitimately be large — a whole warehouse of CREATE TABLEs.
MAX_DDL_BYTES = 8 * 1024 * 1024


@router.post("/connect", response_model=ConnectResponse)
async def connect(response: Response, file: UploadFile = File(...)) -> ConnectResponse:
    """Validate a service-account key and open a session.

    The key is parsed, used to build a client, verified against BigQuery, and
    then only the resulting client object is retained — in memory, for the
    session TTL. The uploaded bytes are never written to disk and never appear
    in a response or a log line.
    """
    raw = await file.read()
    if not raw:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The uploaded file is empty.")
    if len(raw) > MAX_KEY_BYTES:
        # Literal 413 rather than a starlette constant: the name for this code
        # was changed upstream and the old spelling now emits a deprecation.
        raise HTTPException(
            413,
            f"File is {len(raw)} bytes; a service-account key should be well under {MAX_KEY_BYTES}.",
        )

    try:
        info = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, f"Could not parse the file as JSON: {exc}"
        ) from exc

    try:
        info = validate_service_account_info(info)
    except InvalidServiceAccount as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    try:
        client = bigquery_service.build_client(info)
        bigquery_service.verify_connection(client)
    except BigQueryConnectionError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
    finally:
        # Drop our own reference to the decoded key material as soon as the
        # client owns it. Python gives no guarantee about zeroing the bytes,
        # but not holding a live reference is the part we control.
        del raw

    context = store.create(
        source=BigQuerySchemaSource(client, str(info.get("project_id"))),
        project_id=str(info.get("project_id")),
        service_account_email=str(info.get("client_email")),
        bq_client=client,
    )
    logger.info(
        "Session %s opened for project %s", context.session_id[:8], context.project_id
    )

    response.set_cookie(
        key=SESSION_COOKIE,
        value=context.session_id,
        httponly=True,
        samesite="lax",
        max_age=int((context.expires_at - context.created_at).total_seconds()),
    )
    return ConnectResponse(
        session_id=context.session_id,
        project_id=context.project_id,
        service_account_email=context.service_account_email,
        expires_at=context.expires_at,
    )


@router.post("/connect/ddl", response_model=ConnectResponse)
async def connect_ddl(response: Response, file: UploadFile = File(...)) -> ConnectResponse:
    """Open a session backed by a DDL script instead of a live warehouse.

    No credentials, no network, no query cost. Everything downstream — key
    inference, PDM assembly, the LDM and CDM stages, charts — behaves
    identically, because they all consume ``RawTable`` + ``DeclaredConstraints``
    rather than anything BigQuery-specific.
    """
    raw = await file.read()
    if not raw:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The uploaded file is empty.")
    if len(raw) > MAX_DDL_BYTES:
        raise HTTPException(413, f"DDL file exceeds the {MAX_DDL_BYTES // (1024 * 1024)} MB limit.")

    text: str | None = None
    for encoding in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Could not decode the file as text.")

    try:
        parsed = parse_ddl(text)
    except DdlParseError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc

    source = DdlSchemaSource(parsed, filename=file.filename)
    context = store.create(
        source=source,
        project_id=source.project_id,
        # No credential is involved, so there is no identity to report.
        service_account_email=f"ddl:{file.filename or 'upload.sql'}",
    )
    logger.info(
        "DDL session %s opened: %d tables parsed, %d metadata tables skipped (%s)",
        context.session_id[:8],
        len(parsed.tables),
        len(parsed.skipped),
        ", ".join(parsed.skipped) or "none",
    )

    response.set_cookie(
        key=SESSION_COOKIE,
        value=context.session_id,
        httponly=True,
        samesite="lax",
        max_age=int((context.expires_at - context.created_at).total_seconds()),
    )
    return ConnectResponse(
        session_id=context.session_id,
        project_id=source.project_id,
        service_account_email=context.service_account_email,
        expires_at=context.expires_at,
    )


@router.post("/disconnect", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(session_id: SessionIdDep, response: Response) -> None:
    """Drop credentials from memory now, keeping generated models."""
    store.disconnect(session_id)
    response.delete_cookie(SESSION_COOKIE)


@router.get("/session", response_model=SessionStatus)
async def session_status(session_id: SessionIdDep) -> SessionStatus:
    """Report session state without requiring live credentials.

    Deliberately depends on the raw id rather than on ``get_session`` so the
    frontend can poll it to discover that credentials have expired, instead of
    finding out from a failed action.
    """
    context = store.get(session_id)
    metadata = store.describe(session_id)
    if context is None and metadata is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown session id.")

    return SessionStatus(
        session_id=session_id,
        connected=context is not None,
        project_id=(context or metadata).project_id if (context or metadata) else None,
        expires_at=context.expires_at if context else None,
        has_pdm=store.has_model(session_id, "pdm"),
        has_ldm=store.has_model(session_id, "ldm"),
        has_cdm=store.has_model(session_id, "cdm"),
        glossary_term_count=store.glossary_count(session_id),
    )


@router.get("/projects", response_model=list[ProjectInfo])
async def get_projects(session: SessionDep) -> list[ProjectInfo]:
    return session.source.list_projects()


@router.get("/datasets", response_model=list[DatasetInfo])
async def get_datasets(session: SessionDep, project: str) -> list[DatasetInfo]:
    try:
        return session.source.list_datasets(project)
    except BigQueryConnectionError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


@router.get("/tables", response_model=list[TableInfo])
async def get_tables(session: SessionDep, project: str, dataset: str) -> list[TableInfo]:
    try:
        return session.source.list_tables(project, dataset)
    except BigQueryConnectionError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
