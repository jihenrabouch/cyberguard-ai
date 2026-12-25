"""Tests d'intégration asynchrones : /health, /chat/sync, /chat/stream (SSE)."""

import json

from backend.app.core.exceptions import RetrieverError

STREAM = "/api/v1/chat/stream"


async def read_stream(client, payload):
    async with client.stream("POST", STREAM, json=payload) as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        return [json.loads(line[5:]) async for line in response.aiter_lines() if line.startswith("data:")]


async def test_health(async_client):
    response = await async_client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


async def test_health_degraded_when_retriever_down(async_client, mock_retriever):
    mock_retriever.ping.return_value = False
    assert (await async_client.get("/health")).json()["status"] == "degraded"


async def test_stream_protocol(async_client, mock_retriever):
    events = await read_stream(async_client, {"prompt": "Comment hacher un mot de passe ?"})
    types = [event["type"] for event in events]
    assert types == ["status", "sources", "status", "token", "token", "token", "done"]
    assert events[1]["citations"][0]["chunk_id"] == "mock-001"
    mock_retriever.search.assert_awaited_once_with("Comment hacher un mot de passe ?", 5)


async def test_stream_reports_retriever_error(async_client, mock_retriever):
    mock_retriever.search.side_effect = RetrieverError("Recherche indisponible.")
    events = await read_stream(async_client, {"prompt": "Question valide"})
    assert events[-1] == {"type": "error", "message": "Recherche indisponible."}


async def test_sync(async_client):
    response = await async_client.post("/api/v1/chat/sync", json={"prompt": "Question valide", "top_k": 3})
    assert response.status_code == 200
    assert response.json()["response"] == "Utilisez Argon2id [1]."


async def test_sync_returns_503_when_retriever_down(async_client, mock_retriever):
    mock_retriever.search.side_effect = RetrieverError("Recherche indisponible.")
    response = await async_client.post("/api/v1/chat/sync", json={"prompt": "Question valide"})
    assert response.status_code == 503


async def test_invalid_payload_is_422(async_client):
    response = await async_client.post(STREAM, json={"prompt": "", "top_k": 50})
    assert response.status_code == 422
