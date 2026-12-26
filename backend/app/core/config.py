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
    bm25_path: Path = ROOT_DIR / "data" / "processed" / "bm25.pkl"
    embedding_model_name: str = "BAAI/bge-m3"
    # Nombre max de recherches simultanées (l'embedding est coûteux en CPU) -> backpressure.
    max_concurrent_retrievals: int = 2

    # --- LLM ---
    # "mock" : réponse extractive sans LLM ; sinon API compatible OpenAI (Ollama, OpenAI, Mistral, vLLM).
    llm_provider: Literal["mock", "ollama", "openai", "mistral", "vllm"] = "mock"
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    openai_api_key: str | None = None
    mistral_api_key: str | None = None
    llm_timeout_s: float = 60.0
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

    @field_validator("bm25_path")
    @classmethod
    def make_path_absolute(cls, value: Path) -> Path:
        return value if value.is_absolute() else ROOT_DIR / value

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    """Instance unique (mise en cache) des paramètres."""
    return Settings()
