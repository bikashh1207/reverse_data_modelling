from services.ontology_service import build_ontology
from models.schemas import PDM, PDMEntity, PDMColumn, PDMRelationship, RelationshipType

def test_ontology_generation():
    pdm = PDM(
        project_id="test",
        dataset_id="banking",
        entities=[
            PDMEntity(
                name="customer",
                schema="public",
                columns=[
                    PDMColumn(name="customer_id", data_type="STRING", is_primary_key=True),
                    PDMColumn(name="first_name", data_type="STRING"),
                ],
            ),
            PDMEntity(
                name="account",
                schema="public",
                columns=[
                    PDMColumn(name="account_id", data_type="STRING", is_primary_key=True),
                    PDMColumn(name="customer_id", data_type="STRING", is_foreign_key=True),
                ],
            ),
        ],
        relationships=[
            PDMRelationship(
                from_entity="account",
                from_column="customer_id",
                to_entity="customer",
                to_column="customer_id",
                type=RelationshipType.ONE_TO_MANY,
            )
        ],
    )

    odm = build_ontology(pdm)
    assert odm["ontology_name"] == "Banking"
    assert len(odm["classes"]) == 2
    assert len(odm["object_properties"]) == 1
    assert "turtle" in odm
    assert "@prefix owl:" in odm["turtle"]
