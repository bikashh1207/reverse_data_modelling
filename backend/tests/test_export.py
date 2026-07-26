"""Export tests: serialisation must be lossless, and the bundle complete.

The round-trip assertions are the substance here. A serialiser that produces
plausible-looking output but silently drops a field is worse than one that
fails, because the loss only shows up in whatever consumes the export weeks
later. Parsing each format back into the model and comparing to the original
is the only check that rules that out.
"""

from __future__ import annotations

import io
import json
import zipfile

import pytest
import yaml

from models.schemas import CDM, LDM, PDM
from services import export_service
from services.export_service import UnsupportedFormat


@pytest.fixture
def models(credit_risk_pdm: PDM, credit_risk_ldm: LDM, credit_risk_cdm: CDM) -> dict[str, object]:
    return {"pdm": credit_risk_pdm, "ldm": credit_risk_ldm, "cdm": credit_risk_cdm}


# ---------------------------------------------------------------------------
# Round-trips
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,model_type", [("pdm", PDM), ("ldm", LDM), ("cdm", CDM)])
def test_json_round_trip_is_lossless(models, name, model_type) -> None:
    original = models[name]
    restored = model_type.model_validate(json.loads(export_service.serialize(original, "json")))
    assert restored == original


@pytest.mark.parametrize("name,model_type", [("pdm", PDM), ("ldm", LDM), ("cdm", CDM)])
def test_yaml_round_trip_is_lossless(models, name, model_type) -> None:
    original = models[name]
    restored = model_type.model_validate(yaml.safe_load(export_service.serialize(original, "yaml")))
    assert restored == original


def test_yaml_preserves_field_order(credit_risk_pdm: PDM) -> None:
    """Alphabetised YAML would not diff against the JSON, which defeats review."""
    text = export_service.serialize(credit_risk_pdm, "yaml")
    keys = [line.split(":", 1)[0] for line in text.splitlines() if line and not line[0].isspace()]
    assert keys[:3] == ["model_type", "project_id", "dataset_id"]
    assert keys != sorted(keys)


def test_yaml_and_json_agree_on_keys(credit_risk_pdm: PDM) -> None:
    """The two formats must describe the same model, not two dialects of it."""
    as_json = json.loads(export_service.serialize(credit_risk_pdm, "json"))
    as_yaml = yaml.safe_load(export_service.serialize(credit_risk_pdm, "yaml"))
    assert as_json == as_yaml


def test_mermaid_is_an_er_diagram(credit_risk_pdm: PDM) -> None:
    text = export_service.serialize(credit_risk_pdm, "mermaid")
    assert text.lstrip().startswith("erDiagram")
    assert "customer" in text


def test_unknown_format_is_rejected(credit_risk_pdm: PDM) -> None:
    with pytest.raises(UnsupportedFormat):
        export_service.serialize(credit_risk_pdm, "xml")


# ---------------------------------------------------------------------------
# Bundle
# ---------------------------------------------------------------------------


def test_bundle_contains_every_artifact(models, credit_risk_glossary_columns) -> None:
    content = export_service.build_bundle(
        models,
        format="json",
        glossary_columns=credit_risk_glossary_columns,
        profile={"modelType": "PROFILE", "rowCounts": {"customer": 7}},
    )
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = set(archive.namelist())
        assert {"pdm.json", "ldm.json", "cdm.json"} <= names
        assert {"diagrams/pdm.svg", "diagrams/ldm.svg", "diagrams/cdm.svg"} <= names
        assert "glossary/glossary_columns.csv" in names
        assert "profile.json" in names
        assert "MANIFEST.txt" in names

        # The bundled model must be the model, not a truncated stand-in.
        restored = PDM.model_validate(json.loads(archive.read("pdm.json")))
        assert restored == models["pdm"]
        assert archive.read("diagrams/pdm.svg").lstrip().startswith(b"<svg")


def test_bundle_respects_the_requested_format(models) -> None:
    content = export_service.build_bundle(models, format="yaml", include_diagrams=False)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = set(archive.namelist())
        assert "pdm.yaml" in names
        assert not any(n.startswith("diagrams/") for n in names)


def test_bundle_survives_a_missing_model(credit_risk_pdm: PDM) -> None:
    """A session with only a PDM still exports; it just exports less."""
    content = export_service.build_bundle({"pdm": credit_risk_pdm}, format="json")
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert "pdm.json" in archive.namelist()
        assert "ldm.json" not in archive.namelist()


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


def test_export_endpoints(ddl_session_client) -> None:
    client, headers = ddl_session_client

    response = client.get("/api/export/pdm", headers=headers, params={"format": "json"})
    assert response.status_code == 200
    assert PDM.model_validate(response.json())

    response = client.get(
        "/api/export/pdm", headers=headers, params={"format": "yaml", "download": True}
    )
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    assert yaml.safe_load(response.text)["model_type"] == "PDM"

    response = client.get("/api/export/all", headers=headers, params={"format": "json"})
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert "pdm.json" in archive.namelist()


def test_export_all_wins_over_the_model_route(ddl_session_client) -> None:
    """`/all` is a literal path, not a model named "all"."""
    client, headers = ddl_session_client
    assert client.get("/api/export/all", headers=headers).status_code == 200
    assert client.get("/api/export/nonsense", headers=headers).status_code == 404


def test_export_before_generation_is_a_404(ddl_session_empty) -> None:
    client, headers = ddl_session_empty
    response = client.get("/api/export/ldm", headers=headers)
    assert response.status_code == 404
    assert "LDM" in response.json()["detail"]

    # And the bundle says so plainly rather than returning an empty ZIP.
    assert client.get("/api/export/all", headers=headers).status_code == 404


def test_export_requires_a_session() -> None:
    from fastapi.testclient import TestClient

    from main import app

    # A fresh client, so neither the header nor the session cookie is present.
    assert TestClient(app).get("/api/export/pdm").status_code == 401


def test_pdf_endpoint_requires_markup(ddl_session_client) -> None:
    client, headers = ddl_session_client
    response = client.post("/api/export/pdf", headers=headers, json={"title": "Nothing"})
    assert response.status_code == 400


def test_pdf_endpoint_rejects_an_oversized_payload(ddl_session_client) -> None:
    from routers.export import MAX_PDF_PAYLOAD

    client, headers = ddl_session_client
    response = client.post(
        "/api/export/pdf", headers=headers, json={"svg": "x" * (MAX_PDF_PAYLOAD + 1)}
    )
    assert response.status_code == 413
