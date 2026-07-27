from fastapi.testclient import TestClient
from main import app
from pathlib import Path

client = TestClient(app)
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DDL_PATH = REPO_ROOT / "backend" / "data" / "ddl" / "credit_risk.sql"

def test_chat_with_session():
    with DDL_PATH.open("rb") as handle:
        conn = client.post("/api/connect/ddl", files={"file": ("credit_risk.sql", handle, "text/plain")})
    assert conn.status_code == 200
    session_id = conn.json()["session_id"]

    response = client.post("/api/chat", json={"message": "Summarize the model"}, headers={"X-Session-Id": session_id})
    assert response.status_code == 200
    data = response.json()
    assert "reply" in data
    assert len(data["reply"]) > 0
