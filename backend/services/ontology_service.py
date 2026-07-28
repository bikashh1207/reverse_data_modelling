"""Ontology Data Model (ODM) Service.

Translates Physical (PDM), Logical (LDM), and Conceptual (CDM) data models into
a Semantic Knowledge Graph (Web Ontology Language OWL / RDF).
"""

from __future__ import annotations

import logging
from typing import Any
from models.schemas import PDM

logger = logging.getLogger(__name__)

PREFIX_BASE = "http://enterprise.org/ontology/domain"


def build_ontology(pdm: PDM, ldm: dict[str, Any] | None = None, cdm: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build an ODM (Ontology Data Model) graph representation."""
    ontology_name = (pdm.dataset_id or "EnterpriseDomain").title().replace("_", "")

    classes = []
    datatype_properties = []
    object_properties = []

    # Map XML Schema Datatypes
    dtype_map = {
        "STRING": "xsd:string",
        "INT64": "xsd:integer",
        "INTEGER": "xsd:integer",
        "FLOAT64": "xsd:double",
        "FLOAT": "xsd:double",
        "BOOL": "xsd:boolean",
        "BOOLEAN": "xsd:boolean",
        "TIMESTAMP": "xsd:dateTime",
        "DATE": "xsd:date",
    }

    # 1. Classes & Datatype Properties
    for entity in pdm.entities:
        class_name = _camel_case(entity.name)
        ldm_term = ""
        if ldm and "entities" in ldm:
            matched = next((e for e in ldm["entities"] if e.get("name") == entity.name), None)
            if matched:
                ldm_term = matched.get("business_term", "")

        classes.append({
            "id": f":{class_name}",
            "name": class_name,
            "label": ldm_term or _titleize(entity.name),
            "entity": entity.name,
            "description": getattr(entity, "description", None) or f"OWL Class representing physical table {entity.name}",
            "type": "owl:Class",
        })

        for col in entity.columns:
            prop_name = _lower_camel(col.name)
            xsd_type = dtype_map.get(col.data_type.upper(), "xsd:string")
            datatype_properties.append({
                "id": f":{prop_name}",
                "name": prop_name,
                "label": _titleize(col.name),
                "domain": f":{class_name}",
                "range": xsd_type,
                "is_primary_key": col.is_primary_key,
                "is_nullable": getattr(col, "mode", "NULLABLE") == "NULLABLE",
                "type": "owl:DatatypeProperty",
            })

    # 2. Object Properties (Relationships)
    for rel in pdm.relationships:
        from_class = _camel_case(rel.from_entity)
        to_class = _camel_case(rel.to_entity)
        pred = _relationship_predicate(rel.from_entity, rel.from_column, rel.to_entity)

        object_properties.append({
            "id": f":{pred}",
            "predicate": pred,
            "domain": f":{from_class}",
            "range": f":{to_class}",
            "cardinality": rel.type.value,
            "from_column": rel.from_column,
            "to_column": rel.to_column,
            "type": "owl:ObjectProperty",
        })

    # 3. W3C RDF Turtle (.ttl) String representation
    turtle = _generate_turtle(ontology_name, classes, datatype_properties, object_properties)

    return {
        "ontology_name": ontology_name,
        "base_uri": f"{PREFIX_BASE}/{ontology_name}#",
        "classes": classes,
        "object_properties": object_properties,
        "datatype_properties": datatype_properties,
        "turtle": turtle,
    }


def _camel_case(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_"))


def _lower_camel(name: str) -> str:
    parts = name.split("_")
    return parts[0].lower() + "".join(part.capitalize() for part in parts[1:])


def _titleize(name: str) -> str:
    return " ".join(part.capitalize() for part in name.split("_"))


def _relationship_predicate(from_ent: str, from_col: str, to_ent: str) -> str:
    cleaned_col = from_col.replace("_id", "")
    return f"has{_camel_case(cleaned_col or to_ent)}"


def _generate_turtle(name: str, classes: list, dprops: list, oprops: list) -> str:
    lines = [
        "@prefix : <http://enterprise.org/ontology/domain#> .",
        "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
        "",
        f":{name} a owl:Ontology ;",
        f'    rdfs:label "{name} Domain Knowledge Graph" ;',
        f'    rdfs:comment "Auto-generated Web Ontology Data Model derived from Reverse Data Modeling." .',
        "",
        "### OWL Classes ###",
    ]

    for cls in classes:
        lines.append(f"{cls['id']} a owl:Class ;")
        lines.append(f'    rdfs:label "{cls["label"]}" ;')
        lines.append(f'    rdfs:comment "{cls["description"]}" .')
        lines.append("")

    lines.append("### OWL Object Properties (Relationships) ###")
    for op in oprops:
        lines.append(f"{op['id']} a owl:ObjectProperty ;")
        lines.append(f"    rdfs:domain {op['domain']} ;")
        lines.append(f"    rdfs:range {op['range']} .")
        lines.append("")

    lines.append("### OWL Datatype Properties (Attributes) ###")
    for dp in dprops:
        lines.append(f"{dp['id']} a owl:DatatypeProperty ;")
        lines.append(f"    rdfs:domain {dp['domain']} ;")
        lines.append(f"    rdfs:range {dp['range']} .")
        lines.append("")

    return "\n".join(lines)
