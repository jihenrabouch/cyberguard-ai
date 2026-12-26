"""Séance 7 : découpage du corpus, embeddings Ollama, Cross-Encoder, abstention et sondes de santé."""

import json

import httpx
import numpy as np
import pytest
from qdrant_client import QdrantClient
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace

from backend.app.core.config import Settings
from backend.app.services.llm import build_llm
from backend.app.services.rag import chunk_to_citation
from backend.app.services.retrieval import HybridRetriever, UnavailableRetriever, build_retriever
from backend.retrieval.hybrid import (
    BM25Index,
    OllamaEmbedder,
    OllamaTranslator,
    build_dense_index,
    hybrid_search,
    is_french,
    load_indexed_chunks,
)
from backend.retrieval.reranker import OnnxReranker, rerank
from scripts.build_chunks import MAX_CHARS, chunk_document

DOC = """# Password Storage Cheat Sheet

Never store plain text.

## Hashing *Algorithms*

Use Argon2id.

```bash
# ceci est un commentaire, pas un titre
argon2 salt
```

## Empty

## Long

""" + ("A sentence about salts. " * 100)


def chunk(cid, text):
    return {"chunk_id": cid, "text": text, "title": "T", "section": "S", "url": "u", "source_file": f"{cid}.md"}


CHUNKS = [chunk("a", "salt and pepper for passwords"), chunk("b", "session cookies"), chunk("c", "sql injection")]


def embed(texts):
    return [[1.0, float("salt" in t), float("session" in t), float("sql" in t)] for t in texts]


def prefers(word):
    """Faux Cross-Encoder : 0.9 si le passage contient `word`, sinon 0.05."""
    return lambda query, texts: [0.9 if word in t else 0.05 for t in texts]


@pytest.fixture
def client():
    qdrant = QdrantClient(":memory:")
    build_dense_index(qdrant, CHUNKS, embed, collection="t", size=4)
    return qdrant


def make_retriever(client, **options):
    return HybridRetriever(client, embed, BM25Index(CHUNKS), "t", **options)


# ---------------------------------------------------------------- découpage
def test_chunks_follow_markdown_sections():
    chunks = chunk_document("Password_Storage_Cheat_Sheet.md", DOC)
    assert [c["section"] for c in chunks[:2]] == ["Introduction", "Hashing Algorithms"]
    assert "Empty" not in {c["section"] for c in chunks}
    assert "# ceci est un commentaire" in chunks[1]["text"]
    assert chunks[1]["text"].startswith("Password Storage > Hashing Algorithms\n")
    assert chunks[1]["url"].endswith("/Password_Storage_Cheat_Sheet.html#hashing-algorithms")


def test_long_sections_are_split_without_losing_text():
    long = [c for c in chunk_document("X_Cheat_Sheet.md", DOC) if c["section"] == "Long"]
    bodies = [c["text"].split("\n", 1)[1] for c in long]
    assert len(long) > 1 and all(len(b) <= MAX_CHARS for b in bodies)
    assert " ".join(bodies).count("A sentence about salts.") == 100
    assert len({c["chunk_id"] for c in long}) == len(long)


# ---------------------------------------------------------------- moteur
def test_ollama_embedder_contract():
    def handler(request):
        body = json.loads(request.content)
        assert request.url.path == "/api/embed" and body["model"] == "bge-m3"
        return httpx.Response(200, json={"embeddings": [[0.0, 1.0] for _ in body["input"]]})

    embedder = OllamaEmbedder("http://ollama.test", transport=httpx.MockTransport(handler))
    assert embedder(["x", "y"]) == [[0.0, 1.0], [0.0, 1.0]]


@pytest.mark.parametrize(
    "question, french",
    [
        ("Comment stocker les mots de passe ?", True),
        ("Sécuriser les cookies", True),
        ("How should passwords be stored securely?", False),
        ("What is a nonce in a Content Security Policy?", False),
    ],
)
def test_french_detection(question, french):
    assert is_french(question) is french


def test_translator_only_calls_the_llm_for_french_and_survives_an_outage():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"message": {"content": " How to store passwords? "}})

    translate = OllamaTranslator("http://ollama.test", transport=httpx.MockTransport(handler))
    assert translate("How to hash?") == "How to hash?" and not calls
    assert translate("Comment stocker les mots de passe ?") == "How to store passwords?"
    down = OllamaTranslator("http://ollama.test", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert down("Comment stocker les mots de passe ?") == "Comment stocker les mots de passe ?"


def test_bm25_corpus_is_read_back_from_qdrant(client):
    assert {c["chunk_id"] for c in load_indexed_chunks(client, "t")} == {"a", "b", "c"}


def test_onnx_reranker_tokenizes_pairs_and_returns_probabilities(tmp_path, monkeypatch):
    """Vrai tokenizer, session ONNX simulée."""
    tokenizer = Tokenizer(WordLevel({"<s>": 0, "<pad>": 1, "q": 2, "yes": 3, "no": 4}, unk_token="<s>"))
    tokenizer.pre_tokenizer = Whitespace()
    tokenizer.save(str(tmp_path / "tokenizer.json"))

    class FakeSession:
        def __init__(self, *args, **kwargs): ...

        def run(self, _, feeds):
            assert feeds["attention_mask"].tolist() == [[1, 1, 1], [1, 1, 0]]  # paire courte complétée
            return [np.array([[2.0], [0.0]], dtype=np.float32)]

    monkeypatch.setattr("onnxruntime.InferenceSession", FakeSession)
    scores = OnnxReranker(tmp_path)("q", ["yes yes", "no"])
    assert scores == pytest.approx([0.8808, 0.5], abs=1e-4)


def test_rerank_reorders_and_truncates():
    result = rerank(prefers("session"), "q", CHUNKS, top=2)
    assert [r["chunk_id"] for r in result] == ["b", "a"] and result[0]["rerank_score"] == 0.9
    assert rerank(prefers("x"), "q", [], top=2) == []


def test_cross_encoder_can_overrule_fusion_and_steps_are_timed(client):
    timings = {}
    args = (client, embed, BM25Index(CHUNKS), "salt passwords")
    assert hybrid_search(*args, top=1, collection="t")[0]["chunk_id"] == "a"
    reranked = hybrid_search(*args, top=1, collection="t", reranker=prefers("session"), timings=timings)
    assert reranked[0]["chunk_id"] == "b"
    assert set(timings) == {"encode_ms", "dense_ms", "bm25_ms", "rrf_ms", "rerank_ms"}


async def test_retriever_abstains_below_threshold(client):
    relevant = make_retriever(client, reranker=prefers("salt"), min_rerank_score=0.5)
    off_topic = make_retriever(client, reranker=prefers("couscous"), min_rerank_score=0.5)
    assert (await relevant.search("salt", 2))[0]["chunk_id"] == "a"
    assert await off_topic.search("couscous", 2) == []


async def test_missing_reranker_starts_in_degraded_mode(tmp_path, client, monkeypatch):
    monkeypatch.setattr("qdrant_client.QdrantClient", lambda url: client)
    settings = Settings(retriever_mode="hybrid", reranker_path=tmp_path / "absent")
    assert isinstance(await build_retriever(settings), UnavailableRetriever)


# ---------------------------------------------------------------- API
def test_citation_exposes_which_score_it_carries():
    assert chunk_to_citation({**CHUNKS[0], "rrf_score": 0.03}).score_type == "rrf"
    citation = chunk_to_citation({**CHUNKS[0], "rrf_score": 0.03, "rerank_score": 0.97})
    assert (citation.score_type, citation.score) == ("cross_encoder", 0.97)


async def test_ollama_uses_qwen_at_the_configured_address():
    llm = build_llm(Settings(_env_file=None, llm_provider="ollama", ollama_base_url="http://ollama:11434"))
    assert llm.model == "qwen3.5:4b" and str(llm._client.base_url) == "http://ollama:11434/v1/"
    assert llm.extra_body == {"reasoning_effort": "none"}  # pas de phase de réflexion avant le premier token
    await llm.aclose()


async def test_readiness_is_503_when_search_is_down(async_client, mock_retriever):
    assert (await async_client.get("/health/ready")).status_code == 200
    mock_retriever.ping.return_value = False
    assert (await async_client.get("/health/ready")).status_code == 503
    assert (await async_client.get("/health")).status_code == 200  # la sonde de vie ne redémarre pas l'API
