"""Routes HTTP : /health, /api/v1/chat/stream, /api/v1/chat/sync, /api/v1/history."""

import asyncio

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from ..core.database import get_db_session
from ..core.exceptions import ServiceUnavailableError
from ..models.chat import ChatMessageModel
from ..schemas.chat import (
    CitationDTO,
    ErrorResponse,
    HealthCheckResponse,
    HistoryResponse,
    MessageDTO,
    QueryRequest,
    QueryResponse,
)
from ..services.rag import RagService

APP_VERSION = "1.0.0"

health_router = APIRouter()
router = APIRouter(prefix="/api/v1")


def get_rag_service(request: Request) -> RagService:
    """Injection de dépendance : le service est construit une fois dans le lifespan."""
    return request.app.state.rag


async def _probe(coro, timeout: float = 2.0) -> bool:
    try:
        return bool(await asyncio.wait_for(coro, timeout))
    except Exception:
        return False


# --------------------------------------------------------------------------------------
@health_router.get("/health", response_model=HealthCheckResponse, tags=["Observabilité"])
async def health(rag: RagService = Depends(get_rag_service), db: AsyncSession = Depends(get_db_session)):
    """Sonde en parallèle PostgreSQL, le moteur de recherche (Qdrant) et le LLM."""

    async def probe_db() -> bool:
        await db.execute(text("SELECT 1"))
        return True

    postgres, qdrant, llm = await asyncio.gather(
        _probe(probe_db()), _probe(rag.retriever.ping()), _probe(rag.llm.ping())
    )
    services = {"postgresql": postgres, "qdrant": qdrant, "llm": llm}
    return HealthCheckResponse(
        status="healthy" if all(services.values()) else "degraded", version=APP_VERSION, services=services
    )


@health_router.get(
    "/health/ready",
    tags=["Observabilité"],
    summary="Sonde de disponibilité (200 ou 503)",
    responses={503: {"model": ErrorResponse}},
)
async def ready(rag: RagService = Depends(get_rag_service), db: AsyncSession = Depends(get_db_session)):
    """503 si l'instance ne peut pas répondre à une question. `/health` reste à 200 : c'est la sonde de vie."""
    report = await health(rag, db)
    if not (report.services["postgresql"] and report.services["qdrant"]):
        raise ServiceUnavailableError("PostgreSQL ou le moteur de recherche est indisponible.")
    return {"status": "ready"}


# --------------------------------------------------------------------------------------
@router.post(
    "/chat/stream",
    tags=["RAG"],
    summary="Réponse RAG en streaming (SSE)",
    response_class=EventSourceResponse,
    responses={
        200: {
            "description": "Flux `text/event-stream` : événements `status`, `sources`, `token`, `done` ou `error`.",
            "content": {
                "text/event-stream": {
                    "example": 'data: {"type":"status","message":"Recherche…"}\n\n'
                    'data: {"type":"token","content":"Utilisez "}\n\n'
                    'data: {"type":"done","session_id":"test-123","total_latency_ms":420.5,"ttft_ms":180.2}\n\n'
                }
            },
        },
        422: {"model": ErrorResponse, "description": "Requête invalide."},
    },
)
async def chat_stream(payload: QueryRequest, rag: RagService = Depends(get_rag_service)):
    """Chaque événement est une ligne `data: {JSON}` suivie d'une ligne vide (structure : `StreamChunkDTO`)."""

    async def frames():
        async for event in rag.event_generator(payload):
            yield event.model_dump_json(exclude_none=True)

    return EventSourceResponse(frames(), sep="\n", ping=15)


@router.post(
    "/chat/sync",
    response_model=QueryResponse,
    tags=["RAG"],
    summary="Réponse RAG complète (sans streaming)",
    responses={422: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
)
async def chat_sync(payload: QueryRequest, rag: RagService = Depends(get_rag_service)):
    """Même pipeline que le streaming, mais la réponse n'est renvoyée qu'une fois complète (évaluations, batch)."""
    tokens: list[str] = []
    citations: list[CitationDTO] = []
    latency_ms = 0.0
    async for event in rag.event_generator(payload):
        if event.type == "token":
            tokens.append(event.content or "")
        elif event.type == "sources":
            citations = event.citations or []
        elif event.type == "done":
            latency_ms = event.total_latency_ms or 0.0
        elif event.type == "error":
            raise ServiceUnavailableError(event.message or "Service indisponible.")
    return QueryResponse(
        session_id=payload.session_id,
        query=payload.prompt,
        response="".join(tokens).strip(),
        citations=citations,
        latency_ms=latency_ms,
    )


@router.get(
    "/history",
    response_model=HistoryResponse,
    tags=["Historique"],
    summary="Historique paginé des messages",
    responses={503: {"model": ErrorResponse}},
)
async def history(
    limit: int = Query(10, ge=1, le=100, description="Taille de la page."),
    offset: int = Query(0, ge=0, description="Nombre de messages à sauter."),
    session_id: str | None = Query(None, max_length=64, description="Restreindre à une conversation."),
    db: AsyncSession = Depends(get_db_session),
):
    filters = [ChatMessageModel.session_id == session_id] if session_id else []
    try:
        total = await db.scalar(select(func.count()).select_from(ChatMessageModel).where(*filters))
        rows = await db.scalars(
            select(ChatMessageModel)
            .where(*filters)
            .order_by(ChatMessageModel.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    except (SQLAlchemyError, OSError) as exc:  # asyncpg lève OSError si PostgreSQL est arrêté
        raise ServiceUnavailableError("La base de données est indisponible.") from exc
    items = [
        MessageDTO(
            id=m.id,
            session_id=m.session_id,
            role=m.role,
            content=m.content,
            latency_ms=m.latency_ms,
            ttft_ms=m.ttft_ms,
            citations=m.citations_data or [],
            created_at=m.created_at,
        )
        for m in rows
    ]
    return HistoryResponse(total=total or 0, limit=limit, offset=offset, items=items)
