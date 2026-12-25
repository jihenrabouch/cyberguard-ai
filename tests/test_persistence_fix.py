"""Séance 4 : persistance d'un flux coupé, journal d'audit et base indisponible."""

from sqlalchemy import select
from sqlalchemy.exc import OperationalError

from backend.app.core.database import AsyncSessionLocal, get_db_session
from backend.app.models import AuditLogModel, ChatMessageModel
from backend.app.schemas.chat import QueryRequest


async def rows(model, session_id):
    async with AsyncSessionLocal() as db:
        return list(await db.scalars(select(model).where(model.session_id == session_id)))


async def consume_then_close(client, session_id, events):
    app = client._transport.app
    stream = app.state.rag.event_generator(QueryRequest(prompt="Question valide", session_id=session_id))
    for _ in range(events):
        await anext(stream)
    await stream.aclose()
    await app.state.rag.drain()


async def test_question_saved_when_stopped_before_answer(async_client):
    await consume_then_close(async_client, "stop-early", 1)
    contents = {m.role: m.content for m in await rows(ChatMessageModel, "stop-early")}
    assert contents == {"user": "Question valide", "assistant": "[réponse interrompue]"}


async def test_partial_answer_and_audit_saved_when_stopped(async_client):
    await consume_then_close(async_client, "stop-mid", 4)
    contents = {m.role: m.content for m in await rows(ChatMessageModel, "stop-mid")}
    assert contents["assistant"] == "Utilisez  [réponse interrompue]"
    [audit] = await rows(AuditLogModel, "stop-mid")
    assert audit.status == "interrupted" and audit.prompt_tokens > 0


async def test_complete_answer_is_saved_once(async_client):
    await async_client.post("/api/v1/chat/sync", json={"prompt": "Question valide", "session_id": "full"})
    assert len(await rows(ChatMessageModel, "full")) == 2
    [audit] = await rows(AuditLogModel, "full")
    assert audit.status == "ok" and audit.completion_tokens > 0


async def test_history_returns_503_when_database_is_down(async_client):
    class DownSession:
        async def scalar(self, *args):
            raise OperationalError("select", {}, Exception("down"))

    app = async_client._transport.app
    app.dependency_overrides[get_db_session] = lambda: DownSession()
    response = await async_client.get("/api/v1/history")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "service_unavailable"
