"""Moteur RAG hybride - CyberGuard AI.

Pipeline complet, avec mesure des latences par etape :
  1. encodage de la requete (bi-encoder)
  2. recherche dense Qdrant (top-20)
  3. recherche lexicale BM25 (top-20)
  4. fusion par rangs RRF (k=60)
  5. reranking Cross-Encoder (top-5)
  6. generation de la reponse avec Gemini (TTFT mesure en streaming)

Le BM25 est reconstruit a partir des MEMES points que Qdrant (scroll de la
collection), ce qui garantit que les deux voies travaillent sur les memes chunks.

Utilisation :
    from app.services.rag_engine import RAGEngine
    engine = RAGEngine()
    res = engine.retrieve("Why use a salt for passwords?")   # sans LLM
    res = engine.ask("Why use a salt for passwords?")        # avec Gemini

Variables d'environnement :
    GEMINI_API_KEY   cle API Google AI Studio (necessaire pour ask() uniquement)
    GEMINI_MODEL     modele Gemini (defaut : gemini-3.5-flash-lite)
"""
from __future__ import annotations

import logging
import os
import re
import time
from typing import Any

logger = logging.getLogger("rag_engine")

RRF_K = 60

SYSTEM_PROMPT = (
    "You are an application-security assistant. Answer ONLY from the context excerpts provided. "
    "Cite the excerpts you use as [1], [2]. Do not add any fact that is not in the context. "
    "LANGUAGE RULE: always answer in the same language as the user's question "
    "(English question -> English answer, French question -> French answer). "
    "If the context does not contain the answer, reply with exactly one sentence, in the question's language: "
    "English: \"I cannot find this information in the corpus.\" "
    "French: \"Je ne trouve pas cette information dans le corpus.\""
)


# --------------------------------------------------------------------------- #
# Fonctions utilitaires pures (testables sans modele ni Qdrant)
# --------------------------------------------------------------------------- #
def tokenize(text: str) -> list[str]:
    """Tokenisation BM25 : minuscules, mots alphanumeriques (ignore la ponctuation)."""
    return re.findall(r"\w+", text.lower())


def make_hit(payload: dict[str, Any], point_id: Any) -> dict[str, Any]:
    """Construit un 'hit' normalise. chunk_id = doc_id#chunk_index (identifiant lisible)."""
    doc_id = payload.get("doc_id") or payload.get("source") or "unknown"
    idx = payload.get("chunk_index")
    return {
        "chunk_id": f"{doc_id}#{idx if idx is not None else point_id}",
        "doc_id": payload.get("doc_id", ""),
        "source": payload.get("source", ""),
        "chunk_index": idx,
        "content": payload.get("content", ""),
    }


def reciprocal_rank_fusion(
    dense: list[dict[str, Any]],
    sparse: list[dict[str, Any]],
    k: int = RRF_K,
    top_n: int = 20,
) -> list[dict[str, Any]]:
    """Fusion RRF : score(d) = somme sur chaque liste de 1 / (k + rang)."""
    scores: dict[str, float] = {}
    pool: dict[str, dict[str, Any]] = {}
    for hits in (dense, sparse):
        for rank, hit in enumerate(hits, 1):
            cid = hit["chunk_id"]
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
            pool[cid] = {**pool.get(cid, {}), **hit}  # conserve score_dense ET score_sparse
    ordered = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:top_n]
    fused = []
    for cid, score in ordered:
        hit = dict(pool[cid])
        hit["score_rrf"] = score
        fused.append(hit)
    return fused


def _ms(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000.0


# --------------------------------------------------------------------------- #
# Moteur
# --------------------------------------------------------------------------- #
class RAGEngine:
    def __init__(
        self,
        qdrant_host: str = "localhost",
        qdrant_port: int = 6333,
        collection: str = "rag_enterprise_docs",
        embedding_model: str = "all-MiniLM-L6-v2",
        reranker_model: str = "BAAI/bge-reranker-base",
        gemini_model: str | None = None,
    ) -> None:
        # Imports lourds ici pour que le module reste importable sans torch.
        from qdrant_client import QdrantClient
        from rank_bm25 import BM25Okapi
        from sentence_transformers import CrossEncoder, SentenceTransformer

        self.collection = collection
        self.gemini_model = gemini_model or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        self._gemini = None

        logger.info("Connexion a Qdrant %s:%s", qdrant_host, qdrant_port)
        self.client = QdrantClient(host=qdrant_host, port=qdrant_port, check_compatibility=False)
        logger.info("Chargement du bi-encoder %s", embedding_model)
        self.embedder = SentenceTransformer(embedding_model)
        logger.info("Chargement du cross-encoder %s", reranker_model)
        self.reranker = CrossEncoder(reranker_model)

        self.bm25_hits: list[dict[str, Any]] = self._load_chunks()
        logger.info("Construction de l'index BM25 sur %d chunks", len(self.bm25_hits))
        self.bm25 = BM25Okapi([tokenize(h["content"]) for h in self.bm25_hits])

    # -- chargement du corpus depuis Qdrant --------------------------------- #
    def _load_chunks(self) -> list[dict[str, Any]]:
        hits: list[dict[str, Any]] = []
        offset = None
        while True:
            points, offset = self.client.scroll(
                self.collection, limit=256, offset=offset,
                with_payload=True, with_vectors=False,
            )
            hits.extend(make_hit(p.payload or {}, p.id) for p in points)
            if offset is None:
                break
        if not hits:
            raise RuntimeError(f"Collection '{self.collection}' vide ou introuvable.")
        return hits

    # -- etapes du pipeline ------------------------------------------------- #
    def _dense_search(self, query_vec: list[float], limit: int) -> list[dict[str, Any]]:
        res = self.client.query_points(
            collection_name=self.collection, query=query_vec,
            limit=limit, with_payload=True,
        ).points
        out = []
        for p in res:
            hit = make_hit(p.payload or {}, p.id)
            hit["score_dense"] = float(p.score)
            out.append(hit)
        return out

    def _sparse_search(self, query: str, limit: int) -> list[dict[str, Any]]:
        scores = self.bm25.get_scores(tokenize(query))
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:limit]
        out = []
        for i in order:
            if scores[i] > 0.0:
                hit = dict(self.bm25_hits[i])
                hit["score_sparse"] = float(scores[i])
                out.append(hit)
        return out

    def _rerank(self, query: str, candidates: list[dict[str, Any]], top_k: int) -> list[dict[str, Any]]:
        if not candidates:
            return []
        scores = self.reranker.predict([[query, c["content"]] for c in candidates])
        ranked = []
        for cand, score in zip(candidates, scores):
            hit = dict(cand)
            hit["score_cross"] = float(score)
            ranked.append(hit)
        ranked.sort(key=lambda h: h["score_cross"], reverse=True)
        return ranked[:top_k]

    # -- retrieval complet -------------------------------------------------- #
    def retrieve(self, query: str, top_k: int = 5, n_candidates: int = 20) -> dict[str, Any]:
        """Retrieval hybride + reranking. Retourne aussi la baseline dense seule."""
        t: dict[str, float] = {}

        t0 = time.perf_counter()
        qvec = self.embedder.encode(query, normalize_embeddings=True).tolist()
        t["encode_ms"] = _ms(t0)

        t0 = time.perf_counter()
        dense = self._dense_search(qvec, n_candidates)
        t["dense_ms"] = _ms(t0)

        t0 = time.perf_counter()
        sparse = self._sparse_search(query, n_candidates)
        t["sparse_ms"] = _ms(t0)

        t0 = time.perf_counter()
        fused = reciprocal_rank_fusion(dense, sparse, k=RRF_K, top_n=n_candidates)
        t["rrf_ms"] = _ms(t0)

        t0 = time.perf_counter()
        final = self._rerank(query, fused, top_k)
        t["rerank_ms"] = _ms(t0)

        t["retrieval_total_ms"] = sum(t.values())
        return {
            "query": query,
            "dense_only": dense[:top_k],   # baseline : recherche dense seule
            "sparse": sparse[:top_k],
            "fused": fused,
            "final": final,                # apres RRF + cross-encoder
            "contexts": [h["content"] for h in final],
            "timings_ms": t,
        }

    # -- generation --------------------------------------------------------- #
    @property
    def gemini(self):
        if self._gemini is None:
            key = os.getenv("GEMINI_API_KEY")
            if not key:
                raise RuntimeError("GEMINI_API_KEY absente de l'environnement.")
            from google import genai
            self._gemini = genai.Client(api_key=key)
        return self._gemini

    @staticmethod
    def build_prompt(query: str, hits: list[dict[str, Any]]) -> str:
        ctx = "\n\n".join(f"[{i}] (source: {h['source']})\n{h['content']}" for i, h in enumerate(hits, 1))
        return f"Context:\n{ctx}\n\nQuestion: {query}\n\nAnswer (same language as the question):"

    def generate(self, query: str, hits: list[dict[str, Any]], retries: int = 3) -> tuple[str, float, float]:
        """Retourne (reponse, TTFT en ms, duree totale de generation en ms)."""
        from google.genai import types

        prompt = self.build_prompt(query, hits)
        config = types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT, temperature=0.0)
        for attempt in range(1, retries + 1):
            try:
                t0 = time.perf_counter()
                ttft, parts = None, []
                for chunk in self.gemini.models.generate_content_stream(
                    model=self.gemini_model, contents=prompt, config=config
                ):
                    if chunk.text:
                        if ttft is None:
                            ttft = _ms(t0)
                        parts.append(chunk.text)
                return "".join(parts).strip(), ttft or _ms(t0), _ms(t0)
            except Exception as exc:  # quota gratuit (429) : on attend puis on retente
                msg = str(exc)
                if attempt < retries and ("429" in msg or "RESOURCE_EXHAUSTED" in msg):
                    logger.warning("Quota Gemini atteint, nouvelle tentative dans 25 s...")
                    time.sleep(25)
                    continue
                raise
        raise RuntimeError("Generation impossible.")  # pragma: no cover

    def ask(self, query: str, top_k: int = 5) -> dict[str, Any]:
        """Pipeline complet : retrieval + generation Gemini."""
        res = self.retrieve(query, top_k=top_k)
        answer, ttft, gen = self.generate(query, res["final"])
        res["answer"] = answer
        res["timings_ms"]["ttft_ms"] = ttft
        res["timings_ms"]["generation_ms"] = gen
        res["timings_ms"]["total_before_display_ms"] = res["timings_ms"]["retrieval_total_ms"] + ttft
        return res
