"""Configuration centralisée de l'application (Pydantic Settings v2).

Objectif : lire toute la configuration depuis les variables d'environnement / le fichier `.env`
(jamais de secret dans le code), avec des valeurs par défaut qui fonctionnent en local avec
le `docker-compose.yml` du dépôt.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> parents[3] = racine du dépôt
ROOT_DIR = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",  # le .env contient d'autres clés (Langfuse, etc.) : on les ignore
    )

    # --- Général ---
    environment: str = "development"
    log_level: str = "INFO"
    # Origines autorisées par CORS (séparées par des virgules). Jamais "*" avec credentials.
    cors_origins: str = "http://localhost:3000,http://localhost:5173"

    # --- PostgreSQL (valeurs par défaut = docker-compose.yml) ---
    database_url: str = "postgresql+asyncpg://appuser:supersecretdevpassword@localhost:5432/federateur_dev"

    # --- Retrieval ---
    # "hybrid" : vrai moteur de la séance 3 (Qdrant + BM25 + RRF) ; "mock" : mini-corpus de démo.
    retriever_mode: Literal["hybrid", "mock"] = "hybrid"
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "owasp_chunks"
    # "ollama" : BGE-M3 servi par Ollama (aucun PyTorch) ; "local" : sentence-transformers dans le processus.
    # Les deux produisent des vecteurs BGE-M3 de dimension 1024 : l'index reste le même.
    embedding_provider: Literal["ollama", "local"] = "ollama"
    ollama_base_url: str = "http://localhost:11434"
    ollama_embedding_model: str = "bge-m3"
    embedding_model_name: str = "BAAI/bge-m3"
    # Cross-Encoder ONNX (scripts/download_reranker.py). Vide = pas de reranking.
    reranker_path: Path | None = ROOT_DIR / "models" / "bge-reranker-base"
    rerank_candidates: int = 10
    # En dessous de ce score du meilleur passage, l'assistant s'abstient sans appeler le LLM.
    # 0.01 sépare nettement les questions du corpus (>= 0.2) des questions hors sujet (<= 0.001) :
    # voir docs/fiche_evaluation_ia.md.
    min_rerank_score: float = 0.01
    # Traduit les questions françaises en anglais (langue du corpus) avant la recherche, avec le LLM d'Ollama.
    translate_queries: bool = True
    # Nombre max de recherches simultanées (l'embedding est coûteux en CPU) -> backpressure.
    max_concurrent_retrievals: int = 2

    # --- LLM ---
    # "mock" : réponse extractive sans LLM ; sinon API compatible OpenAI (Ollama, OpenAI, Mistral, vLLM).
    llm_provider: Literal["mock", "ollama", "openai", "mistral", "vllm"] = "ollama"
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    openai_api_key: str | None = None
    mistral_api_key: str | None = None
    # Large : un chargement à froid du modèle peut dépasser 30 s, et l'interrompre le ferait repartir de zéro.
    llm_timeout_s: float = 120.0
    # Prix en USD pour 1000 tokens (0 pour un modèle local) : sert au coût estimé dans audit_logs.
    llm_usd_per_1k_input: float = 0.0
    llm_usd_per_1k_output: float = 0.0

    @field_validator("database_url")
    @classmethod
    def force_async_driver(cls, value: str) -> str:
        """`postgresql://...` (driver synchrone) est converti en `postgresql+asyncpg://...`."""
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+asyncpg://", 1)
        return value

    @field_validator("reranker_path", mode="before")
    @classmethod
    def make_path_absolute(cls, value: str | Path | None) -> Path | None:
        return ROOT_DIR / value if value else None  # un chemin déjà absolu reste inchangé

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Instance unique (mise en cache) des paramètres."""
    return Settings()
