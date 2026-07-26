"""Shared data models for the PDM / LDM / CDM pipeline.

Two field names in the agreed wire format collide with Python or Pydantic:

* ``schema`` on a PDM entity shadows a deprecated ``BaseModel`` attribute, which
  Pydantic v2 rejects outright.
* ``from`` on a CDM relationship is a Python keyword.

Both are declared with a safe Python name plus an alias, and :class:`WireModel`
flips ``by_alias`` on by default so ``model_dump()`` always emits the agreed
external shape rather than the internal one.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class WireModel(BaseModel):
    """Base model that serializes using field aliases by default."""

    model_config = ConfigDict(populate_by_name=True)

    def model_dump(self, **kwargs: Any) -> dict[str, Any]:
        kwargs.setdefault("by_alias", True)
        return super().model_dump(**kwargs)

    def model_dump_json(self, **kwargs: Any) -> str:
        kwargs.setdefault("by_alias", True)
        return super().model_dump_json(**kwargs)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class FieldMode(str, Enum):
    NULLABLE = "NULLABLE"
    REQUIRED = "REQUIRED"
    REPEATED = "REPEATED"


class RelationshipType(str, Enum):
    ONE_TO_ONE = "one-to-one"
    ONE_TO_MANY = "one-to-many"
    MANY_TO_MANY = "many-to-many"


class KeyProvenance(str, Enum):
    """How a key was determined.

    ``DECLARED`` comes from BigQuery's INFORMATION_SCHEMA constraint tables and
    is authoritative. ``HEURISTIC`` comes from column-name matching and is a
    guess — the UI surfaces the difference so nobody mistakes one for the other.
    """

    DECLARED = "declared"
    HEURISTIC = "heuristic"


class LogicalType(str, Enum):
    """Abstracted, warehouse-agnostic types used by the LDM."""

    TEXT = "Text"
    INTEGER = "Integer"
    DECIMAL = "Decimal"
    DATE = "Date"
    BOOLEAN = "Boolean"
    IDENTIFIER = "Identifier"


# ---------------------------------------------------------------------------
# PDM
# ---------------------------------------------------------------------------


class ColumnReference(WireModel):
    table: str
    column: str


class PDMColumn(WireModel):
    name: str
    data_type: str = Field(description="Native BigQuery type, e.g. STRING, INT64, TIMESTAMP")
    mode: FieldMode = FieldMode.NULLABLE
    is_primary_key: bool = False
    is_foreign_key: bool = False
    references: ColumnReference | None = None
    description: str | None = None
    key_provenance: KeyProvenance | None = Field(
        default=None,
        description="Set when this column is a PK or FK; distinguishes declared from inferred keys.",
    )


class PDMEntity(WireModel):
    name: str = Field(description="Original BigQuery table name")
    schema_name: str = Field(alias="schema", description="BigQuery dataset name")
    columns: list[PDMColumn] = Field(default_factory=list)
    partition_column: str | None = None
    clustering_fields: list[str] = Field(default_factory=list)
    row_count: int | None = None
    last_modified: datetime | None = None
    is_junction: bool = Field(
        default=False,
        description="Bridge table: every column is a key and it carries 2+ foreign keys.",
    )

    def column(self, name: str) -> PDMColumn | None:
        return next((c for c in self.columns if c.name == name), None)

    @property
    def primary_keys(self) -> list[PDMColumn]:
        return [c for c in self.columns if c.is_primary_key]


class PDMRelationship(WireModel):
    from_entity: str
    from_column: str
    to_entity: str
    to_column: str
    type: RelationshipType
    provenance: KeyProvenance = KeyProvenance.HEURISTIC


class PDM(WireModel):
    model_type: Literal["PDM"] = "PDM"
    project_id: str | None = None
    dataset_id: str | None = None
    generated_at: datetime | None = None
    entities: list[PDMEntity] = Field(default_factory=list)
    relationships: list[PDMRelationship] = Field(default_factory=list)

    def entity(self, name: str) -> PDMEntity | None:
        return next((e for e in self.entities if e.name == name), None)


# ---------------------------------------------------------------------------
# LDM
# ---------------------------------------------------------------------------


class LDMAttribute(WireModel):
    name: str = Field(description="Business-facing attribute name")
    logical_type: LogicalType
    is_primary_key: bool = False
    is_foreign_key: bool = False
    references: ColumnReference | None = None
    required: bool = False
    description: str | None = None
    source_column: str | None = Field(
        default=None,
        description="Originating PDM column name. Preserves PDM->LDM lineage.",
    )


class LDMEntity(WireModel):
    name: str = Field(description="Business-facing entity name")
    domain: str | None = Field(default=None, description="Business domain from the glossary")
    definition: str | None = None
    glossary_term: str | None = Field(
        default=None, description="Glossary term this entity was mapped to, if any."
    )
    source_entity: str | None = Field(
        default=None, description="Originating PDM table name. Preserves PDM->LDM lineage."
    )
    attributes: list[LDMAttribute] = Field(default_factory=list)
    is_junction: bool = False
    normalization_note: str | None = Field(
        default=None, description="Flagged for normalization review, with the reason."
    )


class LDMRelationship(WireModel):
    from_entity: str
    from_attribute: str | None = None
    to_entity: str
    to_attribute: str | None = None
    type: RelationshipType
    label: str | None = Field(default=None, description='Business phrasing, e.g. "Customer places Order"')


class LDM(WireModel):
    model_type: Literal["LDM"] = "LDM"
    generated_at: datetime | None = None
    entities: list[LDMEntity] = Field(default_factory=list)
    relationships: list[LDMRelationship] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# CDM
# ---------------------------------------------------------------------------


class CDMConcept(WireModel):
    name: str
    definition: str | None = None
    domain: str | None = None
    attributes: list[str] = Field(
        default_factory=list, description="Key business attributes only — names, no types."
    )
    source_entities: list[str] = Field(
        default_factory=list, description="LDM entities collapsed into this concept."
    )


class CDMRelationship(WireModel):
    from_concept: str = Field(alias="from")
    to_concept: str = Field(alias="to")
    label: str = Field(description='e.g. "places", "belongs to", "manages"')
    cardinality: str = Field(description='e.g. "1:N", "1:1", "N:M"')


class CDM(WireModel):
    model_type: Literal["CDM"] = "CDM"
    generated_at: datetime | None = None
    concepts: list[CDMConcept] = Field(default_factory=list)
    relationships: list[CDMRelationship] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Glossary
# ---------------------------------------------------------------------------


class GlossaryColumnEntry(WireModel):
    """One row of a column-level data glossary.

    Field names and order match the ``data_glossary`` table in the warehouse
    DDL exactly, so a glossary produced here can be loaded straight back.

    A row with an empty ``physical_column`` describes the *entity* rather than
    a column; ``regulatory_tag`` carries the business domain on those rows.
    """

    table_name: str
    physical_column: str = ""
    data_type: str = ""
    is_nullable: str = ""
    business_entity: str = ""
    business_term: str = ""
    regulatory_tag: str = ""
    confidence: str = ""
    source_of_definition: str = ""
    definition: str = ""
    open_question: str = ""

    @field_validator("*", mode="before")
    @classmethod
    def _blank_none(cls, value: Any) -> str:
        if value is None:
            return ""
        return str(value).strip()

    @property
    def is_entity_row(self) -> bool:
        return not self.physical_column

    @property
    def nullable(self) -> bool:
        """Optionality, defaulting to nullable when unstated.

        Assuming NOT NULL from silence would render optional relationships as
        mandatory in the diagram, which is the more misleading error.
        """
        return self.is_nullable.strip().upper() not in {"NO", "N", "FALSE", "0", "REQUIRED"}


class GlossaryTerm(WireModel):
    term: str
    definition: str = ""
    synonyms: list[str] = Field(default_factory=list)
    source_tables: list[str] = Field(default_factory=list)
    domain: str = ""

    @field_validator("term", "definition", "domain", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> str:
        if value is None:
            return ""
        return str(value).strip()

    @field_validator("synonyms", "source_tables", mode="before")
    @classmethod
    def _clean_list(cls, value: Any) -> list[str]:
        """Accept a real list, a delimited string, or nothing at all.

        Spreadsheet exports routinely carry ``"Client; Account"`` in one cell,
        so a plain string is treated as a delimited list rather than rejected.
        """
        if value is None:
            return []
        if isinstance(value, str):
            parts = value.replace(";", ",").replace("|", ",").split(",")
        elif isinstance(value, (list, tuple, set)):
            parts = [str(v) for v in value]
        else:
            parts = [str(value)]
        return [p.strip() for p in parts if p and str(p).strip()]


# ---------------------------------------------------------------------------
# API request / response payloads
# ---------------------------------------------------------------------------


class ConnectResponse(WireModel):
    """Deliberately carries no credential material back to the client."""

    session_id: str
    project_id: str
    service_account_email: str
    expires_at: datetime


class ProjectInfo(WireModel):
    project_id: str
    friendly_name: str | None = None


class DatasetInfo(WireModel):
    dataset_id: str
    location: str | None = None
    friendly_name: str | None = None


class TableInfo(WireModel):
    table_id: str
    table_type: str = "TABLE"
    row_count: int | None = None
    last_modified: datetime | None = None
    description: str | None = None


class PDMGenerateRequest(WireModel):
    project_id: str
    dataset_id: str
    table_ids: list[str] = Field(
        default_factory=list,
        description="Empty means every table in the dataset.",
    )


class GlossaryUploadResponse(WireModel):
    shape: Literal["column", "term"]
    rows_read: int
    terms_stored: int
    columns_stored: int
    entities_covered: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class GlossaryManualRequest(WireModel):
    terms: list[GlossaryTerm] = Field(default_factory=list)
    columns: list[GlossaryColumnEntry] = Field(default_factory=list)
    replace: bool = Field(
        default=False, description="Replace the stored glossary rather than merging into it."
    )


class GlossaryView(WireModel):
    terms: list[GlossaryTerm] = Field(default_factory=list)
    columns: list[GlossaryColumnEntry] = Field(default_factory=list)
    open_questions: list[GlossaryColumnEntry] = Field(default_factory=list)


class SessionStatus(WireModel):
    session_id: str
    connected: bool
    project_id: str | None = None
    expires_at: datetime | None = None
    has_pdm: bool = False
    has_ldm: bool = False
    has_cdm: bool = False
    glossary_term_count: int = 0
