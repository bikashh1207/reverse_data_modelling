"""FastAPI dependencies for resolving the caller's session."""

from __future__ import annotations

from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, status

from services.session_store import SessionContext, store

SESSION_HEADER = "X-Session-Id"
SESSION_COOKIE = "rdm_session"


def get_session_id(
    x_session_id: Annotated[str | None, Header(alias=SESSION_HEADER)] = None,
    rdm_session: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> str:
    """Read the session id from the header, falling back to the cookie."""
    session_id = x_session_id or rdm_session
    if not session_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Missing session. Call POST /api/connect first, then send the {SESSION_HEADER} header.",
        )
    return session_id


def get_session(session_id: Annotated[str, Depends(get_session_id)]) -> SessionContext:
    """Resolve a live, non-expired session with usable BigQuery credentials.

    Distinguishes three failure modes so the UI can react correctly rather than
    showing one generic error:

    * unknown id            -> 401, start over
    * known but credentials gone (expired, or the backend restarted)
                            -> 401 with ``reason=credentials_expired``; the
                               derived artifacts are still on disk, so the user
                               only needs to re-upload the key
    * live                  -> returns the context and slides the TTL forward
    """
    context = store.get(session_id)
    if context is not None:
        store.touch(session_id)
        return context

    metadata = store.describe(session_id)
    if metadata is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "reason": "credentials_expired",
                "message": (
                    "This session's BigQuery credentials are no longer held in memory "
                    "(the session timed out or the backend restarted). Your glossary and "
                    "generated models are intact — re-upload the service-account key to continue."
                ),
                "session_id": session_id,
            },
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"reason": "unknown_session", "message": "Unknown session id. Call POST /api/connect."},
    )


SessionDep = Annotated[SessionContext, Depends(get_session)]
SessionIdDep = Annotated[str, Depends(get_session_id)]
