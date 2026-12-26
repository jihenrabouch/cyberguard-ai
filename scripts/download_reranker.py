"""Télécharge le Cross-Encoder bge-reranker-base quantifié (ONNX int8, ≈ 280 Mo) dans models/.

Usage : python scripts/download_reranker.py
Ne télécharge rien si les fichiers sont déjà présents ; leur empreinte SHA-256 est vérifiée.
"""

import argparse
import hashlib
import socket
import sys
import urllib.request
from pathlib import Path

REPO = "https://huggingface.co/Xenova/bge-reranker-base/resolve/280bcc27a84e0b898c251e06fddb25171bd9b101"
FILES = {  # nom local -> (chemin dans le dépôt, sha256)
    "tokenizer.json": ("tokenizer.json", "48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c"),
    "model_int8.onnx": ("onnx/model_int8.onnx", "2059d8ef0b6e935b4845e11b38c9af9e9e2e7b91f69fc99efe03254e0a7da8d3"),
}


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="models/bge-reranker-base")
    out = Path(parser.parse_args().out)
    out.mkdir(parents=True, exist_ok=True)
    for name, (remote, expected) in FILES.items():
        target = out / name
        if target.exists() and sha256(target) == expected:
            print(f"{name} : déjà présent")
            continue
        # Nom propre à chaque pod : deux réplicas peuvent partager le même volume.
        partial = target.with_suffix(f".{socket.gethostname()}.part")
        print(f"{name} : téléchargement…", flush=True)
        urllib.request.urlretrieve(f"{REPO}/{remote}", partial)
        if sha256(partial) != expected:
            partial.unlink()
            sys.exit(f"{name} : empreinte SHA-256 inattendue, fichier supprimé")
        partial.replace(target)
        print(f"{name} : OK")


if __name__ == "__main__":
    main()
