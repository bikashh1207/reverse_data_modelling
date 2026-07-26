"""Tests for credential redaction and service-account validation.

These matter more than their size suggests: the failure they prevent is a
long-lived GCP private key written to a log file that outlives the process.
"""

from __future__ import annotations

import logging

import pytest

from security import (
    REDACTED,
    InvalidServiceAccount,
    SecretRedactingFilter,
    redact,
    scrub_text,
    validate_service_account_info,
)

PEM = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBg\nkqhkiG9w0\n-----END PRIVATE KEY-----\n"

VALID_KEY = {
    "type": "service_account",
    "project_id": "my-project",
    "private_key_id": "abc123",
    "private_key": PEM,
    "client_email": "svc@my-project.iam.gserviceaccount.com",
}


# ---------------------------------------------------------------------------
# Scrubbing
# ---------------------------------------------------------------------------


def test_scrub_removes_a_pem_block() -> None:
    text = f"failed to load credentials: {PEM} while connecting"
    scrubbed = scrub_text(text)
    assert "MIIEvQIBADANBg" not in scrubbed
    assert "BEGIN PRIVATE KEY" not in scrubbed
    assert REDACTED in scrubbed
    # Surrounding context is kept so the log line is still diagnosable.
    assert "while connecting" in scrubbed


def test_scrub_handles_a_truncated_pem_in_a_json_fragment() -> None:
    """A traceback often cuts off mid-key, leaving no END marker to match."""
    text = '{"private_key": "-----BEGIN PRIVATE KEY-----\\nMIIEvQIBADAN'
    assert "MIIEvQIBADAN" not in scrub_text(text)


def test_scrub_redacts_sensitive_json_values() -> None:
    text = '{"client_email": "svc@x.iam.gserviceaccount.com", "project_id": "keep-me"}'
    scrubbed = scrub_text(text)
    assert "svc@x.iam.gserviceaccount.com" not in scrubbed
    # Non-sensitive fields survive untouched.
    assert "keep-me" in scrubbed


def test_scrub_leaves_ordinary_text_alone() -> None:
    text = "Generated PDM for project analytics-prod with 12 entities"
    assert scrub_text(text) == text


def test_redact_walks_nested_structures() -> None:
    payload = {
        "outer": {"private_key": PEM, "project_id": "keep-me"},
        "items": [{"api_key": "sk-secret"}, {"name": "fine"}],
    }
    result = redact(payload)
    assert result["outer"]["private_key"] == REDACTED
    assert result["outer"]["project_id"] == "keep-me"
    assert result["items"][0]["api_key"] == REDACTED
    assert result["items"][1]["name"] == "fine"


# ---------------------------------------------------------------------------
# Logging filter
# ---------------------------------------------------------------------------


def test_logging_filter_scrubs_the_formatted_message(caplog: pytest.LogCaptureFixture) -> None:
    """The secret must be removed even when it arrives via a %s argument.

    Filtering the raw format string alone would miss this case entirely, which
    is the most likely way a key actually reaches a log in practice.
    """
    logger = logging.getLogger("test.redaction")
    logger.addFilter(SecretRedactingFilter())

    with caplog.at_level(logging.INFO, logger="test.redaction"):
        logger.info("credential load failed: %s", PEM)

    combined = caplog.text
    assert "MIIEvQIBADANBg" not in combined
    assert REDACTED in combined


def test_logging_filter_scrubs_exception_text() -> None:
    log_filter = SecretRedactingFilter()
    record = logging.LogRecord(
        name="t", level=logging.ERROR, pathname=__file__, lineno=1,
        msg="boom", args=(), exc_info=None,
    )
    record.exc_text = f"Traceback ...\n  key={PEM}"

    assert log_filter.filter(record) is True
    assert "MIIEvQIBADANBg" not in record.exc_text


# ---------------------------------------------------------------------------
# Service-account validation
# ---------------------------------------------------------------------------


def test_valid_key_is_accepted() -> None:
    assert validate_service_account_info(dict(VALID_KEY))["project_id"] == "my-project"


@pytest.mark.parametrize("missing", ["project_id", "private_key", "client_email"])
def test_missing_required_field_is_named_in_the_error(missing: str) -> None:
    payload = dict(VALID_KEY)
    del payload[missing]
    with pytest.raises(InvalidServiceAccount) as exc:
        validate_service_account_info(payload)
    assert missing in str(exc.value)


def test_wrong_credential_type_is_rejected() -> None:
    with pytest.raises(InvalidServiceAccount, match="service_account"):
        validate_service_account_info({"type": "authorized_user"})


def test_non_object_payload_is_rejected() -> None:
    with pytest.raises(InvalidServiceAccount):
        validate_service_account_info(["not", "an", "object"])


def test_malformed_private_key_is_rejected() -> None:
    payload = dict(VALID_KEY, private_key="clearly-not-a-pem")
    with pytest.raises(InvalidServiceAccount, match="PEM"):
        validate_service_account_info(payload)
