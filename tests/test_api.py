"""Tests d'intégration de l'API (SQLite en mémoire fichier, retriever et LLM de démo : aucun service externe)."""

import json
import os
import tempfile

# La configuration doit être posée AVANT l'import de l'application.
_DB_FILE = os.path.join(tempfile.mkdtemp(), "test_api.db")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_DB_FILE}"
os.environ["RETRIEVER_MODE"] = "mock"
os.environ["LLM_PROVIDER"] = "mock"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from backend.app.main import app, create_app  # noqa: E402
from backend.app.schemas.chat import QueryRequest, StreamChunkDTO  # noqa: E402

STREAM = "/api/v1/chat/stream"


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:  # `with` exécute le lifespan (création des tables, services)
        yield c


def read_events(client, body):
    events = []
    with client.stream("POST", STREAM, json=body) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:]))
    return events


# ----------------------------------------------------------------------------- DTOs
def test_query_request_strips_and_defaults():
    req = QueryRequest(prompt="  comment stocker les mots de passe ?  ")
    assert req.prompt == "comment stocker les mots de passe ?"
    assert req.top_k == 5 and len(req.session_id) == 36


@pytest.mark.parametrize(
    "bad",
    [
        {"prompt": "   "},
        {"prompt": "ab"},
        {"prompt": "x" * 501},
        {"prompt": "valide ?", "top_k": 0},
        {"prompt": "valide ?", "extra": 1},
    ],
)
def test_query_request_rejects_invalid(bad):
    with pytest.raises(ValidationError):
        QueryRequest(**bad)


def test_stream_chunk_requires_fields():
    with pytest.raises(ValidationError):
        StreamChunkDTO(type="token")


# ----------------------------------------------------------------------------- Routes
def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "healthy"
    assert body["services"] == {"postgresql": True, "qdrant": True, "llm": True}


def test_stream_event_sequence_and_persistence(client):
    events = read_events(client, {"prompt": "Comment stocker les mots de passe ?", "session_id": "test-123"})
    types = [e["type"] for e in events]
    assert types[0] == "status" and types[1] == "sources" and types[-1] == "done"
    assert types.count("token") > 3
    sources = events[1]["citations"]
    assert sources and sources[0]["document_id"] == "Password_Storage_Cheat_Sheet.md"
    done = events[-1]
    assert done["session_id"] == "test-123" and done["total_latency_ms"] > 0 and done["ttft_ms"] > 0

    hist = client.get("/api/v1/history", params={"session_id": "test-123"}).json()
    assert hist["total"] == 2
    roles = {m["role"]: m for m in hist["items"]}
    assert roles["user"]["content"] == "Comment stocker les mots de passe ?"
    assert roles["assistant"]["citations"][0]["chunk_id"] == "demo-password-storage-0001"
    assert roles["assistant"]["content"].startswith("[Mode démo")


def test_stream_abstains_without_sources(client):
    events = read_events(
        client, {"prompt": "Quelles sont les obligations de conformité RGPD ?", "session_id": "rgpd-1"}
    )
    assert events[1] == {"type": "sources", "citations": []}
    assert "Je ne trouve pas" in "".join(e.get("content", "") for e in events)


def test_stream_filters(client):
    body = {"prompt": "mots de passe session secrets", "session_id": "f-1", "filters": {"title": "Secrets Management"}}
    citations = read_events(client, body)[1]["citations"]
    assert [c["title"] for c in citations] == ["Secrets Management"]


def test_sync(client):
    body = client.post(
        "/api/v1/chat/sync", json={"prompt": "Comment éviter une injection SQL ?", "session_id": "sync-1"}
    ).json()
    assert (
        body["session_id"] == "sync-1"
        and body["response"]
        and body["citations"][0]["title"] == "SQL Injection Prevention"
    )


def test_history_pagination(client):
    page = client.get("/api/v1/history", params={"limit": 1, "offset": 0}).json()
    assert page["limit"] == 1 and len(page["items"]) == 1 and page["total"] >= 2
    assert client.get("/api/v1/history", params={"limit": 0}).status_code == 422


# ----------------------------------------------------------------------------- Erreurs normalisées
@pytest.mark.parametrize("body", [{"prompt": ""}, {"prompt": "ab"}, {}, {"prompt": "valide ?", "top_k": 99}])
def test_validation_error_is_422_with_normalized_body(client, body):
    response = client.post(STREAM, json=body)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error" and error["details"]


def test_unknown_route_is_normalized(client):
    response = client.get("/nope")
    assert response.status_code == 404 and response.json()["error"]["code"] == "http_404"


def test_unhandled_exception_returns_500_without_traceback():
    local = create_app()

    @local.get("/boom")
    async def boom():
        raise RuntimeError("secret interne")

    with TestClient(local, raise_server_exceptions=False) as c:
        response = c.get("/boom")
    assert response.status_code == 500
    assert response.json() == {"error": {"code": "internal_error", "message": "Une erreur interne est survenue."}}
    assert "secret interne" not in response.text


def test_cors_allows_only_listed_origin(client):
    ok = client.options(STREAM, headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    bad = client.options(STREAM, headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers
