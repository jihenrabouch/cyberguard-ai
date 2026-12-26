"""Indexe les chunks dans Qdrant (vecteurs BGE-M3 calculés par Ollama).

Usage (depuis la racine du dépôt, Qdrant lancé et `ollama pull bge-m3` effectué) :
    python scripts/index_chunks.py --chunks data/processed/chunks.jsonl

L'index BM25 n'est plus un fichier à part : l'API le reconstruit au démarrage depuis Qdrant.

Contrôles des critères d'acceptation US-03 : nombre de points Qdrant = nombre de chunks,
indexation en moins de 10 minutes. Le script s'arrête avec une erreur si les chunks sont invalides.
"""

import argparse
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from qdrant_client import QdrantClient

from backend.retrieval.hybrid import COLLECTION, OllamaEmbedder, build_dense_index, load_chunks

REQUIRED_FIELDS = ("chunk_id", "text", "title", "section", "url", "source_file")
MAX_SECONDS = 600

parser = argparse.ArgumentParser()
parser.add_argument("--chunks", default="data/processed/chunks.jsonl")
parser.add_argument("--qdrant-url", default=os.getenv("QDRANT_URL", "http://localhost:6333"))
parser.add_argument("--ollama-url", default=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"))
parser.add_argument("--if-needed", action="store_true", help="ne rien faire si la collection est déjà complète")
parser.add_argument("--check", action="store_true", help="code retour 0 si la collection est complète, 1 sinon")
args = parser.parse_args()

chunks = load_chunks(args.chunks)
print(f"{len(chunks)} chunks chargés")

# Contrôle d'entrée : champs obligatoires et absence de doublons
missing = [c.get("chunk_id", "?") for c in chunks if any(not c.get(f) for f in REQUIRED_FIELDS)]
dups = [cid for cid, n in Counter(c.get("chunk_id") for c in chunks).items() if n > 1]
if missing or dups:
    print(
        f"ERREUR : {len(missing)} chunk(s) avec champ manquant {missing[:5]}, {len(dups)} chunk_id en double {dups[:5]}"
    )
    sys.exit(1)

client = QdrantClient(url=args.qdrant_url)
if args.if_needed or args.check:
    complete = client.collection_exists(COLLECTION) and client.count(COLLECTION).count == len(chunks)
    print(f"Collection {COLLECTION} :", "complète" if complete else "absente ou incomplète")
    if complete or args.check:
        sys.exit(0 if complete else 1)

start = time.time()
n = build_dense_index(client, chunks, OllamaEmbedder(args.ollama_url))
duration = time.time() - start
print(f"Qdrant : {n} points indexés")
print(f"Durée : {duration:.1f} s")

print("Contrôle US-03 : points Qdrant = chunks :", "OK" if n == len(chunks) else f"ÉCHEC ({n} ≠ {len(chunks)})")
print(f"Contrôle US-03 : durée < {MAX_SECONDS} s :", "OK" if duration < MAX_SECONDS else "ÉCHEC")
if n != len(chunks):
    sys.exit(1)
