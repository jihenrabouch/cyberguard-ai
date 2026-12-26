"""Fixtures partagées : aucun service externe (SQLite temporaire, recherche et LLM simulés)."""

import os
import tempfile
from unittest.mock import AsyncMock

# La configuration doit être posée AVANT l'import de l'application.
_DB_FILE = os.path.join(tempfile.mkdtemp(), "tests.db")
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_DB_FILE}"
os.environ["RETRIEVER_MODE"] = "mock"
os.environ["LLM_PROVIDER"] = "mock"

import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from backend.app.main import create_app  # noqa: E402
from backend.app.services.llm import MockLLM  # noqa: E402

POINTS = [
    {
        "chunk_id": "mock-001",
        "title": "Password Storage",
        "section": "Hashing",
        "url": "https://example.org/password",
        "source_file": "Password_Storage_Cheat_Sheet.md",
        "text": "Utilisez Argon2id avec un sel unique par mot de passe.",
        "rrf_score": 0.0328,
    }
]


class FakeLLM:
    """LLM déterministe et instantané."""

    async def stream(self, question, chunks):
        for token in ("Utilisez ", "Argon2id ", "[1]."):
            yield token

    async def ping(self):
        return True

    async def aclose(self):
        return None


@pytest.fixture(autouse=True)
def instant_mock_llm(monkeypatch):
    """Retire la cadence simulée du LLM de démo pour garder une suite rapide."""

    async def stream(self, question, chunks):
        top = chunks[0]
        answer = f"[Mode démo, sans LLM] D'après « {top.get('title', '')} » [1] : {top['text']}"
        for word in answer.split(" "):
            yield word + " "

    monkeypatch.setattr(MockLLM, "stream", stream)


@pytest.fixture
def mock_retriever():
    """Doublure de la recherche Qdrant + BM25."""
    retriever = AsyncMock()
    retriever.search.return_value = POINTS
    retriever.ping.return_value = True
    return retriever


@pytest.fixture
async def async_client(mock_retriever):
    """Client HTTPX branché en mémoire sur l'application (lifespan exécuté)."""
    app = create_app()
    async with app.router.lifespan_context(app):
        app.state.rag.retriever = mock_retriever
        app.state.rag.llm = FakeLLM()
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client
