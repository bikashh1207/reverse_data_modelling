"""Guards against leaking service-account material into logs or responses.

The uploaded credential is a GCP service-account JSON containing an RSA private
key. Defence in depth here is cheap and the failure mode is expensive, so there
are three independent layers:

1. The key is only ever held in memory (see ``services/session_store``).
2. Response models never include a credential field (see ``models/schemas``).
3. Anything that reaches the logger is scrubbed by :class:`SecretRedactingFilter`
   below — so an unhandled ``google.auth`` traceback that happens to embed the
   key text cannot write it to disk.
"""

from __future__ import annotations

import logging
import re
from typing import Any

# Keys whose values must never be logged or echoed.
SENSITIVE_KEYS = frozenset(
    {
        "private_key",
        "private_key_id",
        "client_secret",
        "client_email",
        "refresh_token",
        "access_token",
        "token",
        "authorization",
        "api_key",
        "anthropic_api_key",
    }
)

_PEM_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
    re.DOTALL,
)
# A truncated key — a traceback or a clipped log line can carry the header and
# some key bytes with no END marker and no closing quote, so neither of the
# other two patterns fires. Consume from the header to the end of the JSON
# string value (or the end of the text, whichever comes first).
_PEM_HEADER_RE = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----[^"]*')

# A complete JSON fragment such as  "private_key": "...."
_JSON_SECRET_RE = re.compile(
    r'("(?:%s)"\s*:\s*)"(?:[^"\\]|\\.)*"' % "|".join(sorted(SENSITIVE_KEYS)),
    re.IGNORECASE,
)

REDACTED = "[REDACTED]"

# Fields a valid service-account JSON must carry for us to even attempt a
# connection. Failing fast here produces a usable error message instead of an
# opaque one from deep inside google.auth.
REQUIRED_SERVICE_ACCOUNT_FIELDS = ("type", "project_id", "private_key", "client_email")


def scrub_text(text: str) -> str:
    """Remove PEM blocks and sensitive JSON values from a string.

    Order matters: complete PEM blocks are collapsed first, so the truncated-key
    pattern only ever sees a header that genuinely has no terminator.
    """
    text = _PEM_RE.sub(REDACTED, text)
    text = _PEM_HEADER_RE.sub(REDACTED, text)
    return _JSON_SECRET_RE.sub(rf'\1"{REDACTED}"', text)


def redact(value: Any) -> Any:
    """Recursively replace sensitive values in a nested structure."""
    if isinstance(value, dict):
        return {
            k: (REDACTED if str(k).casefold() in SENSITIVE_KEYS else redact(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return type(value)(redact(v) for v in value)
    if isinstance(value, str):
        return scrub_text(value)
    return value


class SecretRedactingFilter(logging.Filter):
    """Scrub every log record before it reaches a handler.

    Runs on the formatted message so it also catches secrets that arrive via
    ``%s`` args or an embedded traceback, not just literal format strings.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - malformed record, let it through
            return True

        scrubbed = scrub_text(message)
        if scrubbed != message:
            record.msg = scrubbed
            record.args = ()

        if record.exc_text:
            record.exc_text = scrub_text(record.exc_text)
        return True


def install_log_redaction() -> None:
    """Attach the redacting filter to the root logger and every handler.

    Filters on a logger do not apply to records propagated from child loggers,
    so the filter is attached to the *handlers* as well — that is the only
    placement every record is guaranteed to pass through.
    """
    log_filter = SecretRedactingFilter()
    root = logging.getLogger()
    root.addFilter(log_filter)
    for handler in root.handlers:
        handler.addFilter(log_filter)


class InvalidServiceAccount(ValueError):
    """Raised when the uploaded file is not a usable service-account key."""


def validate_service_account_info(info: Any) -> dict[str, Any]:
    """Check the shape of an uploaded service-account JSON.

    Raises :class:`InvalidServiceAccount` with a message that is safe to return
    to the client — it names missing fields but never quotes their values.
    """
    if not isinstance(info, dict):
        raise InvalidServiceAccount("Expected a JSON object at the top level.")

    account_type = info.get("type")
    if account_type != "service_account":
        raise InvalidServiceAccount(
            f"Expected a service-account key (type='service_account'), got type={account_type!r}. "
            "An OAuth client secret or an authorized-user credential will not work here."
        )

    missing = [f for f in REQUIRED_SERVICE_ACCOUNT_FIELDS if not info.get(f)]
    if missing:
        raise InvalidServiceAccount(f"Service-account JSON is missing required field(s): {', '.join(missing)}.")

    if "BEGIN" not in str(info.get("private_key", "")):
        raise InvalidServiceAccount("The 'private_key' field does not look like a PEM block.")

    return info
