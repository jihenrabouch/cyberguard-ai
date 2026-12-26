"""
PoC Moteur RAG Hybride & Reranking Cross-Encoder — Projet Fédérateur AI-BD_BI
Spécialité IA & Big Data / BI — Promotion Terminale (M2)

Fonctionnalités :
1. Recherche Dense via Qdrant (similarité cosinus sur embeddings)
2. Recherche Sparse via BM25 (correspondance lexicale exacte)
3. Fusion par rangs RRF (Reciprocal Rank Fusion)
4. Reranking de haute précision via Cross-Encoder Transformer
5. Mesure instrumentée des latences par étape
"""

import logging
import sys
import time
from typing import Any

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("RAGHybridEngine")

try:
    from qdrant_client import QdrantClient
    from rank_bm25 import BM25Okapi
    from sentence_transformers import CrossEncoder, SentenceTransformer
except ImportError as e:
    logger.error(f"Bibliothèque manquante : {e}")
    logger.error("Veuillez installer : pip install qdrant-client sentence-transformers rank-bm25")
    sys.exit(1)


class HybridRAGEngine:
    """Moteur de retrieval hybride avec Cross-Encoder et fusion RRF."""

    def __init__(
        self,
        qdrant_host: str = "localhost",
        qdrant_port: int = 6333,
        collection_name: str = "rag_enterprise_docs",
        embedding_model_name: str = "all-MiniLM-L6-v2",
        reranker_model_name: str = "BAAI/bge-reranker-base",
    ):
        self.collection_name = collection_name
        logger.info(f"Connexion à Qdrant sur {qdrant_host}:{qdrant_port}...")
        self.client = QdrantClient(host=qdrant_host, port=qdrant_port)

        logger.info(f"Chargement du Bi-Encoder d'embedding : {embedding_model_name}...")
        self.embedder = SentenceTransformer(embedding_model_name)

        logger.info(f"Chargement du Cross-Encoder de reranking : {reranker_model_name}...")
        self.reranker = CrossEncoder(reranker_model_name)

        # Index lexical BM25 local pour la démonstration
        self.bm25_corpus = []
        self.bm25_docs = []
        self.bm25_index = None

    def initialize_bm25_index(self, documents: list[dict[str, Any]]):
        """Initialise l'index BM25 avec les documents fournis."""
        logger.info(f"Construction de l'index BM25 sur {len(documents)} documents...")
        self.bm25_docs = documents
        tokenized_corpus = [doc["content"].lower().split() for doc in documents]
        self.bm25_index = BM25Okapi(tokenized_corpus)
        logger.info("Index BM25 prêt.")

    def dense_search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Recherche sémantique dense dans Qdrant."""
        t0 = time.perf_counter()
        query_vector = self.embedder.encode(query, normalize_embeddings=True).tolist()
        results = self.client.search(collection_name=self.collection_name, query_vector=query_vector, limit=limit)
        latency_ms = (time.perf_counter() - t0) * 1000

        hits = []
        for r in results:
            payload = r.payload or {}
            hits.append(
                {
                    "doc_id": payload.get("doc_id", "unknown"),
                    "content": payload.get("content", ""),
                    "source": payload.get("source", ""),
                    "score_dense": r.score,
                }
            )
        logger.info(f"Dense search complétée en {latency_ms:.2f} ms ({len(hits)} candidats).")
        return hits

    def sparse_search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Recherche lexicale sparse via BM25."""
        if not self.bm25_index:
            logger.warning("Index BM25 non initialisé. Recherche sparse ignorée.")
            return []

        t0 = time.perf_counter()
        tokenized_query = query.lower().split()
        scores = self.bm25_index.get_scores(tokenized_query)
        ranked_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:limit]
        latency_ms = (time.perf_counter() - t0) * 1000

        hits = []
        for idx in ranked_indices:
            if scores[idx] > 0.0:
                doc = self.bm25_docs[idx]
                hits.append(
                    {
                        "doc_id": doc.get("doc_id", str(idx)),
                        "content": doc.get("content", ""),
                        "source": doc.get("source", ""),
                        "score_sparse": float(scores[idx]),
                    }
                )
        logger.info(f"Sparse search complétée en {latency_ms:.2f} ms ({len(hits)} candidats).")
        return hits

    def reciprocal_rank_fusion(
        self, dense_hits: list[dict[str, Any]], sparse_hits: list[dict[str, Any]], k: int = 60, top_n: int = 20
    ) -> list[dict[str, Any]]:
        """Fusionne les listes de résultats sans biais d'échelle."""
        t0 = time.perf_counter()
        rrf_scores: dict[str, float] = {}
        doc_map: dict[str, dict[str, Any]] = {}

        # Calcul du score RRF pour la voie dense
        for rank, hit in enumerate(dense_hits, 1):
            key = hit["content"]
            rrf_scores[key] = rrf_scores.get(key, 0.0) + (1.0 / (k + rank))
            if key not in doc_map:
                doc_map[key] = hit

        # Calcul du score RRF pour la voie sparse
        for rank, hit in enumerate(sparse_hits, 1):
            key = hit["content"]
            rrf_scores[key] = rrf_scores.get(key, 0.0) + (1.0 / (k + rank))
            if key not in doc_map:
                doc_map[key] = hit

        sorted_items = sorted(rrf_scores.items(), key=lambda item: item[1], reverse=True)[:top_n]
        fused_hits = []
        for key, score in sorted_items:
            doc = doc_map[key].copy()
            doc["score_rrf"] = score
            fused_hits.append(doc)

        latency_ms = (time.perf_counter() - t0) * 1000
        logger.info(f"Fusion RRF complétée en {latency_ms:.2f} ms ({len(fused_hits)} candidats).")
        return fused_hits

    def rerank(self, query: str, candidates: list[dict[str, Any]], top_k: int = 5) -> list[dict[str, Any]]:
        """Reclasse les candidats via le Transformer Cross-Encoder."""
        if not candidates:
            return []

        t0 = time.perf_counter()
        pairs = [[query, doc["content"]] for doc in candidates]
        cross_scores = self.reranker.predict(pairs)

        for doc, score in zip(candidates, cross_scores, strict=False):
            doc["score_cross"] = float(score)

        reranked = sorted(candidates, key=lambda d: d["score_cross"], reverse=True)[:top_k]
        latency_ms = (time.perf_counter() - t0) * 1000
        logger.info(f"Cross-Encoder reranking complété en {latency_ms:.2f} ms (Top-{top_k} extrait).")
        return reranked

    def search_hybrid_and_rerank(
        self, query: str, final_top_k: int = 5
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Exécute l'intégralité du pipeline et retourne les candidats avant et après rerank."""
        dense = self.dense_search(query, limit=15)
        sparse = self.sparse_search(query, limit=15)
        fused = self.reciprocal_rank_fusion(dense, sparse, k=60, top_n=20)
        final_top = self.rerank(query, fused, top_k=final_top_k)
        return fused, final_top


if __name__ == "__main__":
    # Démonstration autonome
    engine = HybridRAGEngine()

    # Initialisation de documents synthétiques pour le test
    dummy_docs = [
        {
            "doc_id": "d1",
            "source": "finances.pdf",
            "content": "Le chiffre d'affaires consolidé s'élève à 150 millions d'euros en 2023.",
        },
        {
            "doc_id": "d2",
            "source": "securite.pdf",
            "content": "La vulnérabilité CVE-2024-38077 affecte le service Windows Remote Desktop Licensing.",
        },
        {
            "doc_id": "d3",
            "source": "rh.pdf",
            "content": "Les accords d'intéressement prévoient une prime annuelle versée en mai.",
        },
        {
            "doc_id": "d4",
            "source": "technique.pdf",
            "content": "Le cluster Kubernetes exploite 12 nœuds de calcul avec autoscaling HPA.",
        },
    ]
    engine.initialize_bm25_index(dummy_docs)

    test_q = "Quelle est la référence de la faille de sécurité Windows ?"
    print(f"\nRequête : '{test_q}'\n")

    fused, final = engine.search_hybrid_and_rerank(test_q, final_top_k=2)

    print("--- TOP APRÈS RERANKING CROSS-ENCODER ---")
    for i, res in enumerate(final, 1):
        print(f"[{i}] Score Cross-Encoder : {res['score_cross']:.4f} | Source : {res['source']}")
        print(f"    Extrait : {res['content']}")
