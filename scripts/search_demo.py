"""Teste la recherche hybride en ligne de commande.

Usage : python scripts/search_demo.py "Comment stocker les mots de passe ?"
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qdrant_client import QdrantClient

from backend.retrieval.hybrid import BM25Index, OllamaEmbedder, hybrid_search, load_indexed_chunks
from backend.retrieval.reranker import OnnxReranker

parser = argparse.ArgumentParser()
parser.add_argument("query")
parser.add_argument("--qdrant-url", default="http://localhost:6333")
parser.add_argument("--reranker", default="models/bge-reranker-base")
parser.add_argument("--top", type=int, default=5)
args = parser.parse_args()

client = QdrantClient(url=args.qdrant_url)
results = hybrid_search(
    client,
    OllamaEmbedder(),
    BM25Index(load_indexed_chunks(client)),
    args.query,
    top=args.top,
    reranker=OnnxReranker(args.reranker),
)
for i, r in enumerate(results, 1):
    print(f"{i}. [{r['rerank_score']:.4f}] {r['title']} > {r['section']}\n   {r['url']}\n   {r['text'][:150]}...\n")
