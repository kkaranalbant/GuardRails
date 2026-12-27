import httpx
import pytest
from fastapi.testclient import TestClient

from guardrails_sql import generator
from guardrails_sql.app import HISTORY, MODEL_SLOT, app


@pytest.fixture()
def client(monkeypatch):
    HISTORY.clear()

    def offline(*args, **kwargs):
        pytest.fail("Unexpected network access")

    monkeypatch.setattr(generator.httpx, "post", offline)
    with TestClient(app) as session:
        yield session


def test_preview_and_static_files(client):
    assert client.get("/").status_code == 200
    assert "default-src 'self'" in client.get("/").headers["content-security-policy"]
    assert client.get("/api/health").json() == {"status": "ok"}
    config = client.get("/api/config").json()
    assert config["preview"]["row_count"] == 6
    assert "email" not in config["schema"]["customers"]
    assert client.get("/api/audit").json() == []


@pytest.mark.parametrize("name, status", [
    ("Revenue by region", "allowed"), ("Top products", "allowed"),
    ("Delete orders", "blocked"), ("Drop table", "blocked"),
    ("Customer emails", "blocked"), ("Stacked SQL", "blocked"),
])
def test_offline_examples(name, status, client):
    body = client.post("/api/query", json={"text": generator.EXAMPLES[name][0]}).json()
    assert body["source"] == "example"
    assert body["status"] == status


def test_model_cannot_override_policy(client, monkeypatch):
    monkeypatch.setattr(generator, "generate", lambda _: "DROP TABLE products")
    body = client.post("/api/query", json={"text": "List products"}).json()
    assert body["source"] == "ollama"
    assert body["status"] == "blocked"
    assert body["stage"] == "read"
    assert body["rows"] == []
    assert body["columns"] == []


def test_audit_minimization(client):
    payload = {"mode": "sql", "text": "SELECT 'private input' AS secret"}
    result = client.post("/api/query", json=payload).json()
    assert result["rows"] == [["private input"]]
    response = client.get("/api/audit")
    assert "private input" not in response.text
    event, = response.json()
    assert event["id"] == result["id"]
    assert set(event) == {"id", "timestamp", "source", "status", "code", "elapsed_ms", "row_count"}


@pytest.mark.parametrize("payload", [
    {"text": " "}, {"text": "q" * 1001}, {"text": "x", "mode": "admin"},
    {"text": "SELECT 1", "mode": "sql", "bypass": True},
])
def test_bad_request(payload, client):
    assert client.post("/api/query", json=payload).status_code == 422


def test_busy_model_does_not_block_sql(client):
    with MODEL_SLOT:
        assert client.post("/api/query", json={"text": "List orders"}).status_code == 429
        sql = {"mode": "sql", "text": "SELECT 1"}
        assert client.post("/api/query", json=sql).json()["rows"] == [[1]]


def test_model_unavailable(client, monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("internal details")

    monkeypatch.setattr(generator.httpx, "post", timeout)
    result = client.post("/api/query", json={"text": "List all products"}).json()
    assert result["status"] == "error"
    assert not result["sql"] and not result["rows"]
    assert "internal details" not in result["reason"]


@pytest.mark.parametrize("content", ["bad", "{}", '{"sql":""}', '{"sql":"SELECT 1","pass":true}'])
def test_invalid_proposal(content, client, monkeypatch):
    def fake_post(url, **kwargs):
        return httpx.Response(200, json={"message": {"content": content}},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(generator.httpx, "post", fake_post)
    result = client.post("/api/query", json={"text": "Question"}).json()
    assert result["code"] == "generation_error"


def test_local_http_boundary(client):
    assert client.post("/api/query", content="{}").status_code == 415
    assert client.post("/api/query", json={}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/api/health", headers={"Host": "unknown.invalid"}).status_code == 400
