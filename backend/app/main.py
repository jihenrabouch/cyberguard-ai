"""Point d'entrée FastAPI : lifespan, CORS, handlers d'erreurs, routes.

Lancer depuis la RACINE du dépôt :
    uvicorn backend.app.main:app --reload --port 8000
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.routes import APP_VERSION, health_router, router
from .core.config import get_settings
from .core.database import AsyncSessionLocal, Base, engine
from .core.exceptions import register_exception_handlers
from .models import chat as _models  # noqa: F401  (enregistre les tables dans Base.metadata)
from .services.llm import build_llm
from .services.rag import RagService
from .services.retrieval import build_retriever

logger = logging.getLogger("cyberguard")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Démarrage : tables SQL, moteur de recherche, client LLM. Arrêt : fermeture propre des ressources."""
    settings = get_settings()
    logger.info("Démarrage de CyberGuard AI (%s)…", settings.environment)

    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)  # en production : migrations Alembic
    except Exception:
        logger.exception("PostgreSQL injoignable : avez-vous lancé `docker compose up -d` ?")
        raise

    retriever = await build_retriever(settings)
    llm = build_llm(settings)
    app.state.rag = RagService(
        retriever, llm, AsyncSessionLocal, settings.llm_usd_per_1k_input, settings.llm_usd_per_1k_output
    )
    logger.info("API prête.")

    yield  # <- l'application sert les requêtes

    logger.info("Arrêt de CyberGuard AI…")
    await app.state.rag.drain()  # termine les écritures encore en cours
    await llm.aclose()
    await engine.dispose()  # ferme le pool de connexions : aucune fuite


def create_app() -> FastAPI:
    settings = get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    app = FastAPI(
        title="CyberGuard AI API",
        description=(
            "Assistant RAG de sécurité des applications web (corpus OWASP Cheat Sheet Series). "
            "Recherche hybride, réponses sourcées en streaming SSE, abstention si le corpus ne permet pas de répondre."
        ),
        version=APP_VERSION,
        lifespan=lifespan,
        openapi_tags=[
            {"name": "RAG", "description": "Questions en langage naturel, réponses sourcées."},
            {"name": "Historique", "description": "Conversations enregistrées en base."},
            {"name": "Observabilité", "description": "Santé de l'API et de ses dépendances."},
        ],
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,  # liste blanche explicite, jamais "*"
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization", "Accept"],
    )
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(router)
    return app


app = create_app()
