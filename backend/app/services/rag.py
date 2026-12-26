"""Orchestrateur RAG asynchrone : recherche -> sources -> génération en streaming -> persistance.

`event_generator` est le coeur de la séance : un générateur asynchrone qui produit les événements SSE
au fur et à mesure (status, sources, tokens, done). Le client voit le premier token dès qu'il est produit
par le LLM, sans attendre la fin de la génération (TTFT faible).
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..core.exceptions import AppError
from ..models.chat import utcnow
from ..schemas.chat import SNIPPET_MAX_CHARS, CitationDTO, QueryRequest, StreamChunkDTO
from .llm import LLMClient, build_messages
from .persistence import save_exchange
from .retrieval import Retriever

logger = logging.getLogger("cyberguard.rag")

ABSTENTION_MESSAGE = (
    "Je ne trouve pas d'information suffisante dans le corpus OWASP pour répondre à cette question. "
    "Essayez de la reformuler ou de la préciser."
)
INTERRUPTED_MARK = "[réponse interrompue]"


def estimate_tokens(text: str) -> int:
    """Estimation (environ 4 caractères par token) : le fournisseur ne renvoie pas le compte exact en streaming."""
    return (len(text) + 3) // 4


def chunk_to_citation(chunk: dict) -> CitationDTO:
    text = chunk["text"]
    reranked = "rerank_score" in chunk
    return CitationDTO(
        chunk_id=chunk["chunk_id"],
        document_id=chunk.get("source_file") or chunk["chunk_id"],
        title=chunk.get("title"),
        section=chunk.get("section"),
        url=chunk.get("url"),
        score=round(float(chunk["rerank_score"] if reranked else chunk.get("rrf_score", 0.0)), 6),
        score_type="cross_encoder" if reranked else "rrf",
        content_snippet=text if len(text) <= SNIPPET_MAX_CHARS else text[: SNIPPET_MAX_CHARS - 1] + "…",
    )


def apply_filters(chunks: list[dict], filters: dict | None) -> list[dict]:
    """Filtre d'égalité sur les métadonnées (insensible à la casse pour les chaînes)."""
    if not filters:
        return chunks

    def matches(chunk: dict) -> bool:
        for key, wanted in filters.items():
            value = chunk.get(key)
            if isinstance(wanted, str) and isinstance(value, str):
                if value.casefold() != wanted.casefold():
                    return False
            elif value != wanted:
                return False
        return True

    return [c for c in chunks if matches(c)]


class RagService:
    def __init__(
        self,
        retriever: Retriever,
        llm: LLMClient,
        session_factory: async_sessionmaker[AsyncSession],
        usd_per_1k_input: float = 0.0,
        usd_per_1k_output: float = 0.0,
    ):
        self.retriever = retriever
        self.llm = llm
        self.session_factory = session_factory
        self.usd_per_1k_input = usd_per_1k_input
        self.usd_per_1k_output = usd_per_1k_output
        self._pending: set[asyncio.Task] = set()

    async def drain(self) -> None:
        """Attend les écritures en cours (appelé à l'arrêt de l'application)."""
        if self._pending:
            await asyncio.gather(*self._pending)

    def _schedule_save(self, **exchange) -> asyncio.Task:
        """Écrit dans une tâche indépendante : la déconnexion du client ne peut pas l'annuler."""
        task = asyncio.create_task(self._persist(**exchange))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)
        return task

    async def _persist(self, *, payload, chunks, answer, status, **fields) -> None:
        called_llm = bool(chunks) and status != "abstention"
        prompt_tokens = (
            sum(estimate_tokens(m["content"]) for m in build_messages(payload.prompt, chunks)) if called_llm else 0
        )
        completion_tokens = estimate_tokens(answer) if called_llm else 0
        audit = {
            "model": getattr(self.llm, "model", "mock"),
            "status": status,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "estimated_cost_usd": (prompt_tokens * self.usd_per_1k_input + completion_tokens * self.usd_per_1k_output)
            / 1000,
        }
        if status in ("interrupted", "error"):
            answer = f"{answer} {INTERRUPTED_MARK}".strip()
        try:
            async with self.session_factory() as session:
                await save_exchange(
                    session,
                    session_id=payload.session_id,
                    prompt=payload.prompt,
                    answer=answer,
                    audit=audit,
                    **fields,
                )
        except Exception:
            logger.exception("Échec de la persistance de l'échange (session %s)", payload.session_id)

    async def event_generator(self, payload: QueryRequest) -> AsyncIterator[StreamChunkDTO]:
        start = time.perf_counter()
        asked_at = utcnow()
        parts: list[str] = []
        ttft_ms: float | None = None
        chunks: list[dict] = []
        citations: list[CitationDTO] = []
        status = "interrupted"
        saved = False

        def exchange() -> dict:
            return {
                "payload": payload,
                "chunks": chunks,
                "answer": "".join(parts),
                "status": status,
                "citations": citations,
                "asked_at": asked_at,
                "latency_ms": round((time.perf_counter() - start) * 1000, 2),
                "ttft_ms": ttft_ms,
            }

        try:
            # 1) Statut : le client sait immédiatement que la recherche a démarré.
            yield StreamChunkDTO(
                type="status", message="Recherche hybride (dense + BM25) et reranking dans le corpus OWASP…"
            )

            # 2) Recherche (appel bloquant déporté dans un thread par le retriever).
            fetch = min(payload.top_k * 5, 100) if payload.filters else payload.top_k
            chunks = apply_filters(await self.retriever.search(payload.prompt, fetch), payload.filters)
            chunks = chunks[: payload.top_k]
            citations = [chunk_to_citation(c) for c in chunks]

            # 3) Sources : envoyées AVANT la génération pour que l'interface les affiche tout de suite.
            yield StreamChunkDTO(type="sources", citations=citations)

            # 4) Génération en streaming, ou abstention si le corpus ne contient rien.
            if not chunks:
                ttft_ms = round((time.perf_counter() - start) * 1000, 2)
                parts.append(ABSTENTION_MESSAGE)
                yield StreamChunkDTO(type="token", content=ABSTENTION_MESSAGE)
            else:
                yield StreamChunkDTO(type="status", message="Génération de la réponse…")
                async for token in self.llm.stream(payload.prompt, chunks):
                    if ttft_ms is None:
                        ttft_ms = round((time.perf_counter() - start) * 1000, 2)
                    parts.append(token)
                    yield StreamChunkDTO(type="token", content=token)

            status = "ok" if chunks else "abstention"
            total_ms = round((time.perf_counter() - start) * 1000, 2)

            # 5) Persistance : transaction courte ouverte APRÈS le streaming (aucune connexion SQL
            #    n'est gardée pendant la génération). Un échec d'écriture ne casse pas la réponse.
            task = self._schedule_save(**{**exchange(), "latency_ms": total_ms})
            saved = True
            await asyncio.shield(task)

            # 6) Fin du flux.
            yield StreamChunkDTO(type="done", session_id=payload.session_id, total_latency_ms=total_ms, ttft_ms=ttft_ms)

        except asyncio.CancelledError:
            # Le client a fermé la connexion (Ctrl+C de curl, onglet fermé) : on libère tout et on propage.
            logger.info("Flux annulé par le client (session %s)", payload.session_id)
            raise
        except AppError as exc:
            status = "error"
            yield StreamChunkDTO(type="error", message=exc.message)
        except Exception:
            status = "error"
            logger.exception("Erreur inattendue pendant le streaming")
            yield StreamChunkDTO(type="error", message="Une erreur interne est survenue.")
        finally:
            # Flux coupé (bouton Stop, onglet fermé) ou en erreur : la question est quand même conservée.
            if not saved:
                self._schedule_save(**exchange())
