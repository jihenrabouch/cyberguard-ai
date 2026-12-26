"""Adaptateurs *asynchrones* autour du moteur de recherche hybride de la séance 3.

Le moteur `backend/retrieval/hybrid.py` est synchrone (Qdrant, embeddings, BM25). L'appeler tel quel
dans une coroutine bloquerait l'event loop et gèlerait toutes les autres requêtes. Solution :
`asyncio.to_thread(...)` exécute l'appel bloquant dans un thread pendant que la boucle continue de servir.
"""

import asyncio
import logging
import re
from typing import Protocol

from ..core.config import Settings
from ..core.exceptions import RetrieverError
from .llm import PROVIDER_PRESETS

logger = logging.getLogger("cyberguard.retrieval")


class Retriever(Protocol):
    async def search(self, query: str, top_k: int) -> list[dict]: ...

    async def ping(self) -> bool: ...


class HybridRetriever:
    """Recherche hybride réelle : dense (Qdrant, BGE-M3) + BM25, fusion RRF puis Cross-Encoder."""

    def __init__(
        self,
        client,
        embed,
        bm25,
        collection: str,
        max_concurrent: int = 2,
        reranker=None,
        rerank_candidates: int = 10,
        min_rerank_score: float = 0.0,
        translate=None,
    ):
        self.client = client
        self.embed = embed
        self.bm25 = bm25
        self.collection = collection
        self.reranker = reranker
        self.rerank_candidates = rerank_candidates
        self.min_rerank_score = min_rerank_score
        self.translate = translate
        # Backpressure : au plus N recherches en parallèle (l'embedding sature le CPU).
        # Les requêtes supplémentaires attendent leur tour sans bloquer l'event loop.
        self._slots = asyncio.Semaphore(max_concurrent)

    @classmethod
    async def create(cls, settings: Settings) -> "HybridRetriever":
        def _load():  # chargement lourd (modèles, index BM25) : hors de l'event loop
            from qdrant_client import QdrantClient

            from backend.retrieval.hybrid import BgeM3Embedder, BM25Index, OllamaEmbedder, load_indexed_chunks
            from backend.retrieval.reranker import OnnxReranker

            client = QdrantClient(url=settings.qdrant_url)
            embed = (
                OllamaEmbedder(settings.ollama_base_url, settings.ollama_embedding_model)
                if settings.embedding_provider == "ollama"
                else BgeM3Embedder(settings.embedding_model_name)
            )
            reranker = OnnxReranker(settings.reranker_path) if settings.reranker_path else None
            translate = build_translator(settings)
            try:  # charge les deux modèles d'Ollama maintenant plutôt qu'à la première question
                embed(["démarrage"])
                if translate:
                    translate("Quelle est la question ?")
            except Exception:
                logger.warning("Préchauffage impossible : Ollama est-il lancé ?", exc_info=True)
            bm25 = BM25Index(load_indexed_chunks(client, settings.qdrant_collection))
            return client, embed, bm25, reranker, translate

        client, embed, bm25, reranker, translate = await asyncio.to_thread(_load)
        return cls(
            client,
            embed,
            bm25,
            settings.qdrant_collection,
            settings.max_concurrent_retrievals,
            reranker,
            settings.rerank_candidates,
            settings.min_rerank_score,
            translate,
        )

    async def search(self, query: str, top_k: int) -> list[dict]:
        from backend.retrieval.hybrid import hybrid_search

        async with self._slots:
            timings: dict[str, float] = {}
            try:
                chunks = await asyncio.to_thread(
                    hybrid_search,
                    self.client,
                    self.embed,
                    self.bm25,
                    query,
                    k_candidates=max(20, top_k),
                    top=top_k,
                    collection=self.collection,
                    reranker=self.reranker,
                    rerank_candidates=self.rerank_candidates,
                    timings=timings,
                    translate=self.translate,
                )
            except Exception as exc:  # Qdrant coupé, collection absente, etc.
                logger.exception("Échec de la recherche hybride")
                raise RetrieverError("Le moteur de recherche documentaire est indisponible.") from exc
        logger.info("Recherche : %s", timings)
        if self.reranker and chunks and chunks[0]["rerank_score"] < self.min_rerank_score:
            logger.info("Abstention : meilleur score Cross-Encoder %.4f", chunks[0]["rerank_score"])
            return []
        return chunks

    async def ping(self) -> bool:
        return bool(await asyncio.to_thread(self.client.collection_exists, self.collection))


def build_translator(settings: Settings):
    """Traducteur de requêtes, seulement si le LLM est servi par Ollama."""
    from backend.retrieval.hybrid import OllamaTranslator

    if settings.llm_provider != "ollama" or not settings.translate_queries:
        return None
    return OllamaTranslator(settings.ollama_base_url, settings.llm_model or PROVIDER_PRESETS["ollama"][1])


class UnavailableRetriever:
    """Objet nul : l'API démarre quand même (mode dégradé) si le moteur n'a pas pu être chargé."""

    def __init__(self, reason: str):
        self.reason = reason

    async def search(self, query: str, top_k: int) -> list[dict]:
        raise RetrieverError("Le moteur de recherche documentaire n'est pas chargé.")

    async def ping(self) -> bool:
        return False


# --------------------------------------------------------------------------------------
# Mode démo : mini-corpus en mémoire, sans Qdrant ni modèle d'embedding.
# --------------------------------------------------------------------------------------
_DEMO_CHUNKS = [
    {
        "chunk_id": "demo-password-storage-0001",
        "title": "Password Storage",
        "section": "Hachage des mots de passe",
        "url": "https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html",
        "source_file": "Password_Storage_Cheat_Sheet.md",
        "text": "Pour stocker les mots de passe, n'utilisez jamais de chiffrement réversible ni de hachage rapide. "
        "Utilisez un algorithme de hachage lent et salé, de préférence Argon2id, sinon scrypt ou bcrypt, "
        "avec un sel unique par mot de passe et des paramètres de coût adaptés.",
    },
    {
        "chunk_id": "demo-session-management-0001",
        "title": "Session Management",
        "section": "Cookies de session",
        "url": "https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html",
        "source_file": "Session_Management_Cheat_Sheet.md",
        "text": "Les identifiants de session doivent être aléatoires et longs. Le cookie de session doit porter les "
        "attributs Secure, HttpOnly et SameSite, et la session doit être régénérée après l'authentification.",
    },
    {
        "chunk_id": "demo-sql-injection-0001",
        "title": "SQL Injection Prevention",
        "section": "Requêtes paramétrées",
        "url": "https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html",
        "source_file": "SQL_Injection_Prevention_Cheat_Sheet.md",
        "text": "La défense principale contre l'injection SQL consiste à utiliser des requêtes paramétrées plutôt que "
        "de concaténer les entrées utilisateur dans la requête. La validation des entrées complète cette défense.",
    },
    {
        "chunk_id": "demo-secrets-0001",
        "title": "Secrets Management",
        "section": "Stockage des secrets",
        "url": "https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html",
        "source_file": "Secrets_Management_Cheat_Sheet.md",
        "text": "Les secrets (clés d'API, mots de passe de base de données) ne doivent jamais "
        "être versionnés dans Git. "
        "Centralisez-les dans un gestionnaire de secrets, faites-les tourner régulièrement et limitez leurs droits.",
    },
]

_STOPWORDS = {
    "le",
    "la",
    "les",
    "un",
    "une",
    "des",
    "de",
    "du",
    "et",
    "en",
    "au",
    "aux",
    "est",
    "sont",
    "que",
    "qui",
    "quoi",
    "quel",
    "quelle",
    "quels",
    "quelles",
    "pour",
    "par",
    "sur",
    "dans",
    "ce",
    "ces",
    "se",
    "sa",
    "son",
    "comment",
    "faut",
    "il",
    "elle",
    "on",
    "ne",
    "pas",
    "plus",
    "avec",
    "the",
    "a",
    "an",
    "of",
    "to",
    "is",
    "are",
}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower()) if w not in _STOPWORDS and len(w) > 2}


class MockRetriever:
    """Classement par recouvrement de mots-clés sur 4 passages de démonstration."""

    async def search(self, query: str, top_k: int) -> list[dict]:
        await asyncio.sleep(0.05)  # simule la latence réseau, sans bloquer
        q = _words(query)
        scored = []
        for chunk in _DEMO_CHUNKS:
            overlap = len(q & _words(chunk["text"] + " " + chunk["title"]))
            if overlap:
                scored.append((overlap, chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        return [{**c, "rrf_score": round(o / (o + 10), 4)} for o, c in scored[:top_k]]

    async def ping(self) -> bool:
        return True


async def build_retriever(settings: Settings) -> Retriever:
    if settings.retriever_mode == "mock":
        logger.info("Retriever : mode démo (mini-corpus en mémoire).")
        return MockRetriever()
    try:
        retriever = await HybridRetriever.create(settings)
        logger.info("Retriever : recherche hybride chargée (collection %s).", settings.qdrant_collection)
        return retriever
    except Exception as exc:
        logger.exception(
            "Impossible de charger la recherche hybride (Qdrant lancé et collection %s indexée ? reranker "
            "présent dans %s ?). L'API démarre en mode dégradé.",
            settings.qdrant_collection,
            settings.reranker_path,
        )
        return UnavailableRetriever(str(exc))
