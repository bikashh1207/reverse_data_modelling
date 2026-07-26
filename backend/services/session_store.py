"""Session state, split along a deliberate security boundary.

Two kinds of state, stored two different ways:

* **Credentials and the live BigQuery client** live in a process-local dict and
  nowhere else. A GCP service-account JSON contains a long-lived RSA private
  key; writing it to SQLite would turn a short-lived in-memory secret into a
  file on disk that outlives the process, gets picked up by backups, and is
  readable by anything running as the same user. So it is never serialized,
  never logged, and never returned in a response body. It disappears on
  restart, which is the correct trade: reconnecting costs one file upload.

* **Derived artifacts** (glossary terms, generated PDM/LDM/CDM) go to SQLite.
  None of it is sensitive, and persisting it means a backend restart mid-review
  does not throw away a completed model-generation run.

A ``sessions`` row therefore survives a restart while its credentials do not.
:meth:`SessionStore.describe` distinguishes the two cases so the API can say
"your work is still here, but please reconnect" instead of 404-ing.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Literal

from config import settings

# "glossary_columns" holds the column-level glossary. It lives alongside the
# models rather than in the `glossary` table because that table is keyed by
# business term, and a column glossary is keyed by (table, column).
ArtifactKind = Literal["pdm", "ldm", "cdm", "glossary_columns", "profile"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id            TEXT PRIMARY KEY,
    project_id            TEXT NOT NULL,
    service_account_email TEXT NOT NULL,
    created_at            TEXT NOT NULL,
    expires_at            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS artifacts (
    session_id TEXT NOT NULL,
    kind       TEXT NOT NULL,
    payload    TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (session_id, kind)
);

CREATE TABLE IF NOT EXISTS glossary (
    session_id TEXT NOT NULL,
    term_key   TEXT NOT NULL,
    payload    TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (session_id, term_key)
);
"""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class SessionContext:
    """In-memory half of a session. Never persisted."""

    session_id: str
    project_id: str
    service_account_email: str
    created_at: datetime
    expires_at: datetime
    source: Any  # services.schema_source.SchemaSource
    # Present only for BigQuery-backed sessions; a DDL session has no client.
    bq_client: Any = None

    @property
    def is_expired(self) -> bool:
        return _utcnow() >= self.expires_at

    @property
    def source_kind(self) -> str:
        return str(getattr(self.source, "kind", "unknown"))

    @property
    def requires_credentials(self) -> bool:
        """A DDL session holds no secrets, so expiry is a convenience, not a control."""
        return self.source_kind == "bigquery"


@dataclass
class SessionMetadata:
    """Persisted half of a session. Safe to store and return."""

    session_id: str
    project_id: str
    service_account_email: str
    created_at: datetime
    expires_at: datetime


class SessionStore:
    def __init__(self, db_path: Path | None = None, ttl_seconds: int | None = None) -> None:
        self._db_path = Path(db_path or settings.database_path)
        self._ttl = timedelta(seconds=ttl_seconds or settings.session_ttl_seconds)
        self._live: dict[str, SessionContext] = {}
        self._lock = threading.Lock()
        self.init_db()

    # -- database plumbing -------------------------------------------------

    def init_db(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # A fresh connection per operation: sqlite3 connections are not safe to
        # share across threads, and FastAPI dispatches sync endpoints onto a
        # threadpool.
        conn = sqlite3.connect(self._db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            yield conn
            conn.commit()
        finally:
            conn.close()

    # -- lifecycle ---------------------------------------------------------

    def create(
        self,
        *,
        source: Any,
        project_id: str,
        service_account_email: str,
        bq_client: Any = None,
    ) -> SessionContext:
        now = _utcnow()
        context = SessionContext(
            session_id=uuid.uuid4().hex,
            project_id=project_id,
            service_account_email=service_account_email,
            created_at=now,
            expires_at=now + self._ttl,
            source=source,
            bq_client=bq_client,
        )
        with self._lock:
            self._live[context.session_id] = context

        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO sessions "
                "(session_id, project_id, service_account_email, created_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    context.session_id,
                    project_id,
                    service_account_email,
                    now.isoformat(),
                    context.expires_at.isoformat(),
                ),
            )
        return context

    def get(self, session_id: str) -> SessionContext | None:
        """Return the live context, sweeping it if the TTL has elapsed."""
        with self._lock:
            context = self._live.get(session_id)
            if context is None:
                return None
            if context.is_expired:
                del self._live[session_id]
                return None
            return context

    def touch(self, session_id: str) -> None:
        """Slide the expiry window forward on activity."""
        with self._lock:
            context = self._live.get(session_id)
            if context is None or context.is_expired:
                return
            context.expires_at = _utcnow() + self._ttl
            expires_at = context.expires_at
        with self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET expires_at = ? WHERE session_id = ?",
                (expires_at.isoformat(), session_id),
            )

    def describe(self, session_id: str) -> SessionMetadata | None:
        """Persisted metadata, available even after the credentials are gone."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
        if row is None:
            return None
        return SessionMetadata(
            session_id=row["session_id"],
            project_id=row["project_id"],
            service_account_email=row["service_account_email"],
            created_at=datetime.fromisoformat(row["created_at"]),
            expires_at=datetime.fromisoformat(row["expires_at"]),
        )

    def disconnect(self, session_id: str) -> None:
        """Drop credentials immediately; keep derived artifacts."""
        with self._lock:
            self._live.pop(session_id, None)

    def purge(self, session_id: str) -> None:
        """Drop credentials *and* every derived artifact."""
        self.disconnect(session_id)
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM artifacts WHERE session_id = ?", (session_id,))
            conn.execute("DELETE FROM glossary WHERE session_id = ?", (session_id,))

    def sweep_expired(self) -> int:
        """Evict every timed-out credential set. Returns the number removed."""
        with self._lock:
            expired = [sid for sid, ctx in self._live.items() if ctx.is_expired]
            for sid in expired:
                del self._live[sid]
        return len(expired)

    # -- derived artifacts -------------------------------------------------

    def save_model(self, session_id: str, kind: ArtifactKind, payload: dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO artifacts (session_id, kind, payload, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (session_id, kind, json.dumps(payload, default=str), _utcnow().isoformat()),
            )

    def load_model(self, session_id: str, kind: ArtifactKind) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload FROM artifacts WHERE session_id = ? AND kind = ?",
                (session_id, kind),
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def has_model(self, session_id: str, kind: ArtifactKind) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM artifacts WHERE session_id = ? AND kind = ?",
                (session_id, kind),
            ).fetchone()
        return row is not None

    # -- glossary ----------------------------------------------------------

    def replace_glossary(self, session_id: str, terms: list[dict[str, Any]]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM glossary WHERE session_id = ?", (session_id,))
            self._insert_terms(conn, session_id, terms)

    def upsert_glossary(self, session_id: str, terms: list[dict[str, Any]]) -> None:
        with self._connect() as conn:
            self._insert_terms(conn, session_id, terms)

    @staticmethod
    def _insert_terms(
        conn: sqlite3.Connection, session_id: str, terms: list[dict[str, Any]]
    ) -> None:
        now = _utcnow().isoformat()
        conn.executemany(
            "INSERT OR REPLACE INTO glossary (session_id, term_key, payload, updated_at) "
            "VALUES (?, ?, ?, ?)",
            [
                (session_id, str(term.get("term", "")).strip().casefold(), json.dumps(term), now)
                for term in terms
                if str(term.get("term", "")).strip()
            ],
        )

    def load_glossary(self, session_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload FROM glossary WHERE session_id = ? ORDER BY term_key",
                (session_id,),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def delete_glossary_term(self, session_id: str, term: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM glossary WHERE session_id = ? AND term_key = ?",
                (session_id, term.strip().casefold()),
            )
            return cursor.rowcount > 0

    def glossary_count(self, session_id: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM glossary WHERE session_id = ?", (session_id,)
            ).fetchone()
        return int(row["n"]) if row else 0


store = SessionStore()
