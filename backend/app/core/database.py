"""Connexion asynchrone à PostgreSQL : SQLAlchemy 2.0 + asyncpg.

Objectif : ne jamais bloquer l'event loop pendant une requête SQL. Le moteur (`engine`) gère un
pool de connexions ; chaque requête HTTP obtient sa propre `AsyncSession` via `Depends`.
"""

from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from .config import get_settings

settings = get_settings()


class Base(DeclarativeBase):
    """Classe de base déclarative SQLAlchemy 2.0 pour tous les modèles."""


_engine_kwargs: dict = {"echo": False, "pool_pre_ping": True}
if settings.database_url.startswith("postgresql"):
    # Ces paramètres de pool n'existent pas pour SQLite (utilisé uniquement dans les tests).
    _engine_kwargs.update(pool_size=10, max_overflow=20)

engine: AsyncEngine = create_async_engine(settings.database_url, **_engine_kwargs)

# expire_on_commit=False : les objets restent lisibles après commit sans nouvel accès à la base
# (un accès implicite serait impossible en async).
AsyncSessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    """Dépendance FastAPI : une session par requête, fermée (connexion rendue au pool) dans tous les cas."""
    async with AsyncSessionLocal() as session:
        yield session
