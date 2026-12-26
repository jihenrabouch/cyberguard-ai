"""Indexation et recherche hybride (dense Qdrant + BM25) avec fusion RRF.

Contrat d'entrée (fichier JSONL, un chunk par ligne, produit par l'ingestion) :
    {"chunk_id": "Authentication_Cheat_Sheet-0007",
     "text": "...", "title": "Authentication", "section": "Password Storage",
     "url": "https://cheatsheetseries.owasp.org/...", "source_file": "Authentication_Cheat_Sheet.md"}
"""

import json
import re
import time

import httpx

from .reranker import rerank

COLLECTION = "owasp_chunks"
EMBED_MODEL = "BAAI/bge-m3"
VECTOR_SIZE = 1024
RRF_K = 60


def load_chunks(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def tokenize(text):
    return re.findall(r"\w+", text.lower())


class BgeM3Embedder:
    """Callable : liste de textes -> liste de vecteurs normalisés (1024 dimensions)."""

    def __init__(self, model_name=EMBED_MODEL):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name)

    def __call__(self, texts):
        vecs = self.model.encode(texts, normalize_embeddings=True, batch_size=16, show_progress_bar=False)
        return vecs.tolist()


class OllamaEmbedder:
    """Même contrat que BgeM3Embedder, mais le modèle tourne dans Ollama (GPU si disponible).

    Le backend n'a donc besoin ni de PyTorch ni des poids de BGE-M3.
    """

    def __init__(self, base_url="http://localhost:11434", model="bge-m3", timeout_s=120.0, transport=None):
        self.model = model
        self.client = httpx.Client(base_url=base_url, timeout=timeout_s, transport=transport)

    def __call__(self, texts):
        response = self.client.post("/api/embed", json={"model": self.model, "input": texts})
        response.raise_for_status()
        return response.json()["embeddings"]


FRENCH_WORDS = set(
    "le la les un une des du de et est sont que qui quoi quel quelle quels quelles comment pourquoi pour par sur dans "
    "avec sans faut il elle on je mes mon ma ne pas ce cette ces au aux contre entre être doit peut".split()
)


def is_french(text):
    """Heuristique : au moins deux mots-outils français, ou un quart de la question."""
    words = re.findall(r"[^\W\d_]+", text.lower())
    hits = sum(w in FRENCH_WORDS for w in words)
    return hits >= 2 or (hits > 0 and hits * 4 >= len(words))


class OllamaTranslator:
    """Traduit une question française en anglais, la langue du corpus.

    BM25 ne peut pas associer « mot de passe » à « password », et bge-reranker-base n'est entraîné que sur
    l'anglais et le chinois. Le LLM reçoit toujours la question d'origine et répond donc en français.
    """

    PROMPT = (
        "Translate the user's question about web application security from French to English. "
        "Keep technical terms and acronyms. Do not answer it. Output only the translation."
    )

    def __init__(self, base_url="http://localhost:11434", model="qwen3.5:4b", timeout_s=120.0, transport=None):
        self.model = model
        self.client = httpx.Client(base_url=base_url, timeout=timeout_s, transport=transport)

    def __call__(self, question):
        if not is_french(question):
            return question
        messages = [{"role": "system", "content": self.PROMPT}, {"role": "user", "content": question}]
        body = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "num_predict": 200},
        }
        try:
            response = self.client.post("/api/chat", json=body)
            response.raise_for_status()
            return response.json()["message"]["content"].strip() or question
        except (httpx.HTTPError, KeyError, ValueError):
            return question  # la recherche dense, multilingue, fonctionne encore sans traduction


def build_dense_index(client, chunks, embed, collection=COLLECTION, size=VECTOR_SIZE, batch=32):
    from qdrant_client.models import Distance, PointStruct, VectorParams

    if client.collection_exists(collection):
        client.delete_collection(collection)
    client.create_collection(collection, vectors_config=VectorParams(size=size, distance=Distance.COSINE))
    for i in range(0, len(chunks), batch):
        part = chunks[i : i + batch]
        vecs = embed([c["text"] for c in part])
        points = [PointStruct(id=i + j, vector=v, payload=c) for j, (c, v) in enumerate(zip(part, vecs, strict=True))]
        client.upsert(collection, points=points)
    return client.count(collection).count


class BM25Index:
    def __init__(self, chunks):
        from rank_bm25 import BM25Okapi

        self.chunks = chunks
        self.bm25 = BM25Okapi([tokenize(c["text"]) for c in chunks])

    def search(self, query, k=20):
        scores = self.bm25.get_scores(tokenize(query))
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:k]
        return [self.chunks[i] for i in order if scores[i] > 0]


def load_indexed_chunks(client, collection=COLLECTION):
    """Relit les chunks stockés dans Qdrant : BM25 porte ainsi sur les mêmes passages que l'index dense."""
    chunks, offset = [], None
    while True:
        points, offset = client.scroll(collection, limit=256, offset=offset, with_payload=True)
        chunks.extend(p.payload for p in points)
        if offset is None:
            return chunks


def dense_search(client, embed, query, k=20, collection=COLLECTION):
    res = client.query_points(collection, query=embed([query])[0], limit=k, with_payload=True)
    return [{**p.payload, "dense_score": p.score} for p in res.points]


def rrf(rankings, k=RRF_K, top=10):
    """Reciprocal Rank Fusion : score = somme de 1 / (k + rang) sur chaque classement."""
    scores, docs = {}, {}
    for ranking in rankings:
        for rank, doc in enumerate(ranking, start=1):
            cid = doc["chunk_id"]
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
            docs[cid] = doc
    best = sorted(scores, key=scores.get, reverse=True)[:top]
    return [{**docs[c], "rrf_score": scores[c]} for c in best]


def hybrid_search(
    client,
    embed,
    bm25,
    query,
    k_candidates=20,
    top=5,
    collection=COLLECTION,
    reranker=None,
    rerank_candidates=10,
    timings=None,
    translate=None,
):
    """[Traduction ->] dense + BM25 -> RRF [-> Cross-Encoder]. `timings` reçoit la durée de chaque étape en ms."""
    timings = {} if timings is None else timings
    start = time.perf_counter()

    def lap(name):
        nonlocal start
        now = time.perf_counter()
        timings[name] = round((now - start) * 1000, 2)
        start = now

    if translate:
        query = translate(query)
        lap("translate_ms")
    vector = embed([query])
    lap("encode_ms")
    dense = dense_search(client, lambda _: vector, query, k=k_candidates, collection=collection)
    lap("dense_ms")
    lexical = bm25.search(query, k=k_candidates)
    lap("bm25_ms")
    fused = rrf([dense, lexical], top=max(top, rerank_candidates) if reranker else top)
    lap("rrf_ms")
    if reranker is None:
        return fused
    final = rerank(reranker, query, fused, top)
    lap("rerank_ms")
    return final
