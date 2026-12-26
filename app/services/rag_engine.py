"""Moteur RAG synchrone pour les scripts d'évaluation - CyberGuard AI.

Il assemble exactement les mêmes briques que l'API (`backend/`) : embeddings BGE-M3 via Ollama, Qdrant,
BM25, RRF, Cross-Encoder ONNX, prompt système et LLM Qwen via Ollama. Les scores Ragas mesurés ici
décrivent donc le système réellement déployé. La configuration vient du `.env` (voir `.env.example`).

    engine = RAGEngine()
    res = engine.retrieve("Why use a salt for passwords?")   # sans LLM
    res = engine.ask("Why use a salt for passwords?")        # avec Qwen
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from backend.app.core.config import get_settings
from backend.app.services.llm import build_llm
from backend.app.services.retrieval import build_translator
from backend.retrieval.hybrid import BM25Index, OllamaEmbedder, dense_search, hybrid_search, load_indexed_chunks
from backend.retrieval.reranker import OnnxReranker


class RAGEngine:
    def __init__(self) -> None:
        from qdrant_client import QdrantClient

        self.settings = get_settings()
        self.collection = self.settings.qdrant_collection
        self.client = QdrantClient(url=self.settings.qdrant_url)
        self.embedder = OllamaEmbedder(self.settings.ollama_base_url, self.settings.ollama_embedding_model)
        self.reranker = OnnxReranker(self.settings.reranker_path)
        self.translate = build_translator(self.settings)
        self.bm25 = BM25Index(load_indexed_chunks(self.client, self.collection))

    def retrieve(self, query: str, top_k: int = 5) -> dict[str, Any]:
        """Pipeline hybride complet, plus la recherche dense seule comme point de comparaison."""
        timings: dict[str, float] = {}
        final = hybrid_search(
            self.client,
            self.embedder,
            self.bm25,
            query,
            top=top_k,
            collection=self.collection,
            reranker=self.reranker,
            rerank_candidates=self.settings.rerank_candidates,
            timings=timings,
            translate=self.translate,
        )
        timings["retrieval_total_ms"] = sum(timings.values())
        return {
            "query": query,
            "dense_only": dense_search(self.client, self.embedder, query, k=top_k, collection=self.collection),
            "final": final,
            "contexts": [c["text"] for c in final],
            "timings_ms": timings,
        }

    def generate(self, query: str, chunks: list[dict[str, Any]]) -> tuple[str, float, float]:
        """Retourne (réponse, TTFT en ms, durée totale de génération en ms)."""

        async def run() -> tuple[str, float, float]:
            llm = build_llm(self.settings)
            start = time.perf_counter()
            ttft, parts = 0.0, []
            try:
                async for token in llm.stream(query, chunks):
                    ttft = ttft or (time.perf_counter() - start) * 1000
                    parts.append(token)
            finally:
                await llm.aclose()
            return "".join(parts).strip(), ttft, (time.perf_counter() - start) * 1000

        return asyncio.run(run())

    def ask(self, query: str, top_k: int = 5) -> dict[str, Any]:
        """Retrieval + génération, avec la même règle d'abstention que l'API."""
        from backend.app.services.rag import ABSTENTION_MESSAGE

        res = self.retrieve(query, top_k=top_k)
        best = res["final"][0]["rerank_score"] if res["final"] else 0.0
        if best < self.settings.min_rerank_score or not res["final"]:
            answer, ttft, generation = ABSTENTION_MESSAGE, 0.0, 0.0
        else:
            answer, ttft, generation = self.generate(query, res["final"])
        timings = res["timings_ms"]
        timings["ttft_ms"] = ttft
        timings["generation_ms"] = generation
        timings["total_before_display_ms"] = timings["retrieval_total_ms"] + ttft
        return {**res, "answer": answer}
