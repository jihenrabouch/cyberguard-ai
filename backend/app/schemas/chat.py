"""DTOs Pydantic v2 : contrats d'entrée/sortie de l'API.

Objectif : toute donnée qui entre ou sort de l'API est typée et contrainte. Une requête invalide est
rejetée automatiquement (HTTP 422) et la documentation OpenAPI (/docs) est générée à partir de ces modèles.
"""
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------------------
# Entrée
# --------------------------------------------------------------------------------------
class QueryRequest(BaseModel):
    """Requête de chat envoyée par le client."""

    model_config = ConfigDict(
        extra="forbid",  # un champ inconnu est refusé (422) : contrat strict
        str_strip_whitespace=True,  # "  bonjour  " -> "bonjour" ; "   " -> "" -> refusé par min_length
    )

    session_id: str = Field(
        default_factory=lambda: str(uuid4()),
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9_-]+$",
        description="Identifiant de la conversation (UUID généré si absent ; une chaîne simple comme 'test-123' est acceptée).",
        examples=["3f2b8c1e-5d7a-4c11-9b0e-0a1b2c3d4e5f"],
    )
    prompt: str = Field(
        ...,
        min_length=3,
        max_length=500,
        description="Question de l'utilisateur.",
        examples=["Comment stocker les mots de passe de façon sécurisée ?"],
    )
    top_k: int = Field(default=5, ge=1, le=20, description="Nombre de passages injectés dans le contexte du LLM.")
    filters: dict[str, str | int | float | bool] | None = Field(
        default=None,
        description="Filtres sur les métadonnées des chunks (égalité), ex. {\"title\": \"Authentication\"}.",
        examples=[{"title": "Password Storage"}],
    )

    @field_validator("filters")
    @classmethod
    def limit_filters(cls, value):
        if value is not None and len(value) > 10:
            raise ValueError("10 filtres maximum.")
        return value


# --------------------------------------------------------------------------------------
# Sortie : citations et événements SSE
# --------------------------------------------------------------------------------------
class CitationDTO(BaseModel):
    """Un passage du corpus retrouvé et cité dans la réponse."""

    model_config = ConfigDict(frozen=True)

    chunk_id: str = Field(..., description="Identifiant du chunk dans l'index.")
    document_id: str = Field(..., description="Document source (nom du fichier Markdown).")
    title: str | None = Field(default=None, description="Titre du guide OWASP.")
    section: str | None = Field(default=None, description="Section du guide.")
    url: str | None = Field(default=None, description="Lien vers la source officielle.")
    score: float = Field(..., ge=0.0, description="Score de pertinence (RRF).")
    content_snippet: str = Field(..., max_length=500, description="Extrait du passage (500 caractères max).")


# Alias pour les noms utilisés dans l'énoncé / le template.
ChunkCitation = CitationDTO


class StreamChunkDTO(BaseModel):
    """Structure JSON de chaque événement SSE (`data: {...}`).

    Le champ `type` détermine quels autres champs sont renseignés :
      status  -> message
      sources -> citations
      token   -> content
      done    -> session_id, total_latency_ms, ttft_ms
      error   -> message
    """

    type: Literal["status", "sources", "token", "done", "error"]
    message: str | None = None
    content: str | None = None
    citations: list[CitationDTO] | None = None
    session_id: str | None = None
    total_latency_ms: float | None = Field(default=None, ge=0)
    ttft_ms: float | None = Field(default=None, ge=0, description="Time To First Token en millisecondes.")

    @model_validator(mode="after")
    def check_required_fields(self) -> "StreamChunkDTO":
        required = {
            "status": ("message",),
            "error": ("message",),
            "token": ("content",),
            "sources": ("citations",),
            "done": ("session_id", "total_latency_ms"),
        }[self.type]
        missing = [f for f in required if getattr(self, f) is None]
        if missing:
            raise ValueError(f"L'événement '{self.type}' requiert : {', '.join(missing)}")
        return self


StreamEventDTO = StreamChunkDTO


# --------------------------------------------------------------------------------------
# Sortie : réponses REST
# --------------------------------------------------------------------------------------
class QueryResponse(BaseModel):
    """Réponse complète de l'endpoint non-streaming `/api/v1/chat/sync`."""

    session_id: str
    query: str
    response: str
    citations: list[CitationDTO] = Field(default_factory=list)
    latency_ms: float
    timestamp: datetime = Field(default_factory=_utcnow)


class MessageDTO(BaseModel):
    """Un message de l'historique (question utilisateur ou réponse de l'assistant)."""

    id: str
    session_id: str
    role: Literal["user", "assistant"]
    content: str
    latency_ms: float | None = None
    ttft_ms: float | None = None
    citations: list[CitationDTO] = Field(default_factory=list)
    created_at: datetime


class HistoryResponse(BaseModel):
    total: int = Field(..., ge=0, description="Nombre total de messages correspondant au filtre.")
    limit: int
    offset: int
    items: list[MessageDTO]


class HealthCheckResponse(BaseModel):
    status: Literal["healthy", "degraded"]
    version: str
    services: dict[str, bool] = Field(..., description="État de PostgreSQL, Qdrant (retrieval) et du LLM.")
    timestamp: datetime = Field(default_factory=_utcnow)


class ErrorDetail(BaseModel):
    code: str = Field(..., examples=["validation_error"])
    message: str
    details: list[dict[str, Any]] | None = None


class ErrorResponse(BaseModel):
    """Format unique de toutes les erreurs de l'API."""

    error: ErrorDetail
