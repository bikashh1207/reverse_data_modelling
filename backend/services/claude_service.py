"""Claude-assisted LDM and CDM generation.

Model: ``claude-sonnet-4-6``, as specified.

Two constraints of that model shape the design, and both push in the same
direction — toward the parse-and-retry loop rather than an API-level guarantee:

* **Structured outputs are not available on Sonnet 4.6**, so ``output_config``
  cannot constrain the response to a schema.
* **Assistant prefill returns a 400** on 4.6, so the usual trick of seeding the
  reply with ``{`` to force JSON is unavailable too.

So the JSON contract is carried by the system prompt and enforced on our side.
A response that parses as JSON but does not match the schema is treated as
malformed exactly like a syntax error, because a wrong-shaped object breaks
the pipeline just as thoroughly as an unparseable one — it simply breaks later
and less obviously.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Sequence

from pydantic import ValidationError

from config import settings
from models.schemas import (
    CDM,
    LDM,
    GlossaryColumnEntry,
    GlossaryTerm,
    PDM,
)

logger = logging.getLogger(__name__)
call_logger = logging.getLogger("claude.calls")

SYSTEM_PROMPT = (
    "You are a professional data modeler. Return only valid JSON matching the "
    "schema provided. No prose, no markdown code fences, no explanation."
)

RETRY_INSTRUCTION = (
    "Your previous response was not valid JSON. Return only the JSON object."
)

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(?P<body>.*?)\s*```\s*$", re.DOTALL)


class ClaudeUnavailable(RuntimeError):
    """Raised when Claude is not configured or the SDK is missing."""


def is_configured() -> bool:
    return bool(settings.anthropic_api_key)


# ---------------------------------------------------------------------------
# Response handling
# ---------------------------------------------------------------------------


def strip_fences(text: str) -> str:
    """Remove a markdown code fence if the model added one anyway.

    The system prompt forbids fences, but instructions are not guarantees, and
    discarding an otherwise-perfect response over three backticks would be a
    poor trade.
    """
    match = _FENCE_RE.match(text)
    if match:
        return match.group("body")

    # A fence that opened but was truncated before closing.
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[-1] if "\n" in stripped else ""
        if stripped.rstrip().endswith("```"):
            stripped = stripped.rstrip()[:-3]
    return stripped.strip()


def extract_json_object(text: str) -> str:
    """Return the outermost JSON object in ``text``.

    Trailing commentary is more common than leading, so scanning for a balanced
    object from the first ``{`` recovers responses that would otherwise be
    thrown away.
    """
    cleaned = strip_fences(text)
    start = cleaned.find("{")
    if start == -1:
        return cleaned

    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(cleaned)):
        char = cleaned[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return cleaned[start : index + 1]
    return cleaned[start:]


# ---------------------------------------------------------------------------
# API call
# ---------------------------------------------------------------------------


def _client() -> Any:
    if not settings.anthropic_api_key:
        raise ClaudeUnavailable(
            "ANTHROPIC_API_KEY is not set. The deterministic rules engine will be used instead."
        )
    try:
        import anthropic
    except ImportError as exc:  # pragma: no cover - declared dependency
        raise ClaudeUnavailable("The anthropic package is not installed.") from exc
    return anthropic.Anthropic(api_key=settings.anthropic_api_key)


def _invoke(
    client: Any, prompt: str, max_tokens: int, *, purpose: str, attempt: int
) -> tuple[str, dict[str, Any]]:
    started = time.perf_counter()
    response = client.messages.create(
        model=settings.claude_model,
        max_tokens=max_tokens,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )
    latency_ms = (time.perf_counter() - started) * 1000

    text = "".join(block.text for block in response.content if block.type == "text")
    usage = {
        "purpose": purpose,
        "attempt": attempt,
        "model": settings.claude_model,
        "prompt_tokens": getattr(response.usage, "input_tokens", None),
        "completion_tokens": getattr(response.usage, "output_tokens", None),
        "latency_ms": round(latency_ms, 1),
        "stop_reason": response.stop_reason,
    }
    call_logger.info(json.dumps(usage))

    if response.stop_reason == "max_tokens":
        logger.warning(
            "%s hit the %d-token ceiling; the response is truncated and will not parse.",
            purpose, max_tokens,
        )
    return text, usage


def _generate(prompt: str, max_tokens: int, model_cls: type, purpose: str) -> Any:
    """Call Claude, parse, and retry once on malformed output."""
    client = _client()
    text, _ = _invoke(client, prompt, max_tokens, purpose=purpose, attempt=1)

    try:
        return model_cls.model_validate_json(extract_json_object(text))
    except (json.JSONDecodeError, ValidationError, ValueError) as first_error:
        logger.warning("%s: first response was malformed (%s). Retrying once.", purpose, first_error)

    retry_prompt = f"{prompt}\n\n{RETRY_INSTRUCTION}"
    text, _ = _invoke(client, retry_prompt, max_tokens, purpose=purpose, attempt=2)

    try:
        return model_cls.model_validate_json(extract_json_object(text))
    except (json.JSONDecodeError, ValidationError, ValueError) as second_error:
        raise ValueError(
            f"{purpose}: Claude returned malformed output on both attempts. "
            f"Last error: {second_error}"
        ) from second_error


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------


def build_ldm_prompt(
    pdm: PDM,
    glossary_terms: Sequence[GlossaryTerm],
    glossary_columns: Sequence[GlossaryColumnEntry] = (),
) -> str:
    schema_hint = {
        "model_type": "LDM",
        "entities": [
            {
                "name": "UPPER_SNAKE business entity name",
                "domain": "business domain from the glossary",
                "definition": "business definition",
                "glossary_term": "matched glossary term, or null",
                "source_entity": "originating physical table name",
                "is_junction": False,
                "normalization_note": "null, or why this needs review",
                "attributes": [
                    {
                        "name": "attribute name",
                        "logical_type": "Text|Integer|Decimal|Date|Boolean|Identifier",
                        "is_primary_key": False,
                        "is_foreign_key": False,
                        "references": {"table": "ENTITY", "column": "attribute"},
                        "required": False,
                        "description": "business meaning",
                        "source_column": "originating physical column",
                    }
                ],
            }
        ],
        "relationships": [
            {
                "from_entity": "ENTITY",
                "from_attribute": "attribute",
                "to_entity": "ENTITY",
                "to_attribute": "attribute",
                "type": "one-to-many|many-to-many|one-to-one",
                "label": "Customer places Order",
            }
        ],
    }

    return f"""Convert this Physical Data Model into a Logical Data Model.

PHYSICAL DATA MODEL:
{json.dumps(pdm.model_dump(mode="json"), indent=2)}

BUSINESS GLOSSARY (terms):
{json.dumps([t.model_dump(mode="json") for t in glossary_terms], indent=2)}

BUSINESS GLOSSARY (column level — authoritative for optionality via is_nullable):
{json.dumps([c.model_dump(mode="json") for c in glossary_columns], indent=2)}

Instructions:
a. Map each physical table to its closest matching glossary term.
b. Rename entities and attributes using business terminology, removing technical
   prefixes and suffixes. Keep the physical name in `source_entity` and
   `source_column` so lineage is preserved.
c. Infer and label every relationship with its cardinality (one-to-many,
   many-to-many, one-to-one) and a business-readable label.
d. Flag junction and bridge tables for normalization review via
   `normalization_note`. Do not collapse an associative entity that carries its
   own business attributes.
e. Group entities by the business domain given in the glossary.
f. Abstract every physical type to a logical type: Text, Integer, Decimal, Date,
   Boolean, or Identifier. Key columns are Identifier.
g. Set `required` from the glossary's `is_nullable` column, not from the
   physical schema.
h. Drop `created_at` and `updated_at`; retain `source_system`.

Return ONLY a JSON object matching this schema:
{json.dumps(schema_hint, indent=2)}"""


def build_cdm_prompt(ldm: LDM, glossary_terms: Sequence[GlossaryTerm]) -> str:
    schema_hint = {
        "model_type": "CDM",
        "concepts": [
            {
                "name": "business concept",
                "definition": "from the glossary",
                "domain": "business domain",
                "attributes": ["key business attributes only, no types"],
                "source_entities": ["LDM entities collapsed into this concept"],
            }
        ],
        "relationships": [
            {"from": "Concept", "to": "Concept", "label": "places", "cardinality": "1:N"}
        ],
    }

    return f"""Abstract this Logical Data Model into a Conceptual Data Model.

LOGICAL DATA MODEL:
{json.dumps(ldm.model_dump(mode="json"), indent=2)}

BUSINESS GLOSSARY:
{json.dumps([t.model_dump(mode="json") for t in glossary_terms], indent=2)}

Instructions:
a. Collapse logical entities into high-level business concepts. Merge an entity
   with its detail or snapshot variants (for example Customer and Customer
   Address become Customer). Record what you merged in `source_entities`.
b. Express only business-meaningful relationships. No foreign keys, no primary
   keys, no data types.
c. Group concepts by business domain.
d. List only key business attributes as plain names.

Return ONLY a JSON object matching this schema:
{json.dumps(schema_hint, indent=2)}"""


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def generate_ldm(
    pdm: PDM,
    glossary_terms: Sequence[GlossaryTerm],
    glossary_columns: Sequence[GlossaryColumnEntry] = (),
) -> LDM:
    prompt = build_ldm_prompt(pdm, glossary_terms, glossary_columns)
    return _generate(prompt, settings.claude_ldm_max_tokens, LDM, "ldm")


def generate_cdm(ldm: LDM, glossary_terms: Sequence[GlossaryTerm]) -> CDM:
    prompt = build_cdm_prompt(ldm, glossary_terms)
    return _generate(prompt, settings.claude_cdm_max_tokens, CDM, "cdm")
