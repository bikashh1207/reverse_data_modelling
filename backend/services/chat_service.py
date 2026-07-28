"""AI Model Assistant Chat Service.

Answers natural language user questions regarding session data models (PDM,
LDM, CDM, ODM), business terms, foreign key relationships, and data profiling
findings.
"""

from __future__ import annotations

import logging
from typing import Any

from config import settings
from models.schemas import PDM, ProfileReport

logger = logging.getLogger(__name__)


def answer_model_question(
    session_id: str,
    user_message: str,
    pdm: PDM | None,
    ldm: dict[str, Any] | None,
    cdm: dict[str, Any] | None,
    glossary: dict[str, Any] | None,
    profile: ProfileReport | None,
    history: list[dict[str, str]] | None = None,
) -> str:
    """Analyze user prompt against session models and return assistant response."""

    # Build concise context string
    context_lines = []

    if pdm:
        context_lines.append(f"PHYSICAL DATA MODEL (PDM): {len(pdm.entities)} entities, {len(pdm.relationships)} relationships.")
        for entity in pdm.entities[:12]:
            cols = ", ".join(c.name for c in entity.columns)
            pks = ", ".join(c.name for c in entity.primary_keys)
            context_lines.append(f"  Table `{entity.name}` (PKs: [{pks}]): Columns: [{cols}]")
        for rel in pdm.relationships:
            context_lines.append(f"  Relationship: `{rel.from_entity}.{rel.from_column}` -> `{rel.to_entity}.{rel.to_column}` ({rel.type.value})")

    if ldm:
        context_lines.append("\nLOGICAL DATA MODEL (LDM):")
        for ent in ldm.get("entities", [])[:10]:
            name = ent.get("name")
            b_term = ent.get("business_term")
            context_lines.append(f"  Entity `{name}` mapped to business term `{b_term}`")

    if cdm:
        context_lines.append("\nCONCEPTUAL DATA MODEL (CDM):")
        for concept in cdm.get("concepts", [])[:10]:
            c_name = concept.get("name")
            members = ", ".join(concept.get("entities", []))
            context_lines.append(f"  Domain Concept `{c_name}` includes entities: [{members}]")

    if profile and profile.findings:
        context_lines.append(f"\nPROFILING FINDINGS: {len(profile.findings)} issues detected.")
        for f in profile.findings[:8]:
            context_lines.append(f"  [{f.severity.value.upper()}] {f.target}: {f.message}")

    context_str = "\n".join(context_lines)

    # 1. Use Anthropic Claude if API key is present
    if settings.anthropic_api_key:
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=settings.anthropic_api_key)

            messages = []
            if history:
                for msg in history[-6:]:
                    messages.append({"role": msg["role"], "content": msg["content"]})
            messages.append({"role": "user", "content": user_message})

            system_prompt = (
                "You are an expert AI Data Modeling & Enterprise Architecture Assistant. "
                "You are helping a data steward analyze Physical (PDM), Logical (LDM), "
                "Conceptual (CDM), and Ontology data models.\n"
                "Use the following session data model context to answer accurately and concisely in GitHub markdown:\n\n"
                f"{context_str}"
            )

            response = client.messages.create(
                model=settings.claude_model,
                max_tokens=800,
                temperature=0.2,
                system=system_prompt,
                messages=messages,
            )
            return response.content[0].text
        except Exception as exc:
            logger.warning("Claude API chat failed: %s; falling back to rule QA", exc)

    # 2. Deterministic intelligent rule QA engine fallback
    msg_lower = user_message.lower()

    if not pdm:
        return "No Physical Data Model (PDM) loaded in current session yet. Please connect a DDL or BigQuery dataset on the Connect page first."

    # Intent: Summarize PDM
    if any(k in msg_lower for k in ["summary", "overview", "describe", "explain model"]):
        tables_list = ", ".join([f"`{e.name}`" for e in pdm.entities])
        rel_count = len(pdm.relationships)
        res = [
            f"### 📊 Model Summary\n",
            f"The active model contains **{len(pdm.entities)} entities** and **{rel_count} relationships**:\n",
            f"* **Tables**: {tables_list}",
            f"* **Declared Foreign Keys**: {rel_count}",
        ]
        if profile and profile.findings:
            res.append(f"* **Profiling Findings**: {len(profile.findings)} issues detected.")
        return "\n".join(res)

    # Intent: Foreign keys / relationships
    if any(k in msg_lower for k in ["relationship", "foreign key", "fk", "join", "connect"]):
        res = ["### 🔗 Model Relationships\n"]
        for r in pdm.relationships:
            res.append(f"* `{r.from_entity}.{r.from_column}` → `{r.to_entity}.{r.to_column}` (*{r.type.value}*)")
        return "\n".join(res)

    # Intent: Search table or column
    matched_entities = [e for e in pdm.entities if e.name.lower() in msg_lower]
    if matched_entities:
        ent = matched_entities[0]
        cols_formatted = "\n".join([f"  * `{c.name}` ({c.data_type}){' [PK]' if c.is_primary_key else ''}" for c in ent.columns])
        return f"### Entity `{ent.name}` Details\n\n**Columns**:\n{cols_formatted}\n\n**Primary Keys**: `{', '.join([c.name for c in ent.primary_keys])}`"

    # Intent: Profiling findings / defects
    if any(k in msg_lower for k in ["defect", "error", "orphan", "finding", "issue", "null"]):
        if profile and profile.findings:
            res = [f"### ⚠️ Data Profiling Findings ({len(profile.findings)})\n"]
            for f in profile.findings:
                res.append(f"* **[{f.severity.value.upper()}]** `{f.target}`: {f.message}")
            return "\n".join(res)
        return "No profiling errors or defects detected in the current data snapshot. Clean bill of health!"

    # Default fallback answer
    entity_names = ", ".join([f"`{e.name}`" for e in pdm.entities[:5]])
    return (
        f"I analyzed your request regarding the session model.\n\n"
        f"The current dataset has **{len(pdm.entities)} entities** ({entity_names}...) "
        f"and **{len(pdm.relationships)} foreign key relationships**.\n\n"
        f"You can ask me questions such as:\n"
        f"* *'Summarize the dataset schema'*\n"
        f"* *'List all foreign key relationships'*\n"
        f"* *'What are the profiling defects or orphan rows?'*\n"
        f"* *'Explain entity customer'* "
    )
