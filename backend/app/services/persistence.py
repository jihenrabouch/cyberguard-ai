"""Persistance asynchrone des échanges (SQLAlchemy 2.0 + asyncpg)."""

from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.chat import AuditLogModel, ChatMessageModel, ChatSessionModel, utcnow
from ..schemas.chat import CitationDTO

ABSTENTION_LABEL = "assistant"


async def save_exchange(
    session: AsyncSession,
    *,
    session_id: str,
    prompt: str,
    answer: str,
    citations: list[CitationDTO],
    asked_at: datetime,
    latency_ms: float,
    ttft_ms: float | None,
    audit: dict,
) -> None:
    """Enregistre en UNE transaction : la session (si nouvelle), le prompt et la réponse avec ses citations."""
    async with session.begin():  # commit automatique, rollback si exception
        if await session.get(ChatSessionModel, session_id) is None:
            try:
                async with session.begin_nested():  # SAVEPOINT : une collision ne casse pas la transaction
                    session.add(ChatSessionModel(id=session_id, title=prompt[:80]))
                    await session.flush()
            except IntegrityError:
                pass  # une requête concurrente a créé la même session entre-temps : on la réutilise
        session.add(AuditLogModel(session_id=session_id, **audit))
        session.add_all(
            [
                ChatMessageModel(session_id=session_id, role="user", content=prompt, created_at=asked_at),
                ChatMessageModel(
                    session_id=session_id,
                    role="assistant",
                    content=answer,
                    latency_ms=latency_ms,
                    ttft_ms=ttft_ms,
                    citations_data=[c.model_dump() for c in citations],
                    created_at=utcnow(),
                ),
            ]
        )
