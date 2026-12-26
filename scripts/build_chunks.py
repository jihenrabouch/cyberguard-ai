"""Découpe le corpus OWASP (data/raw/*.md) en chunks respectant les sections Markdown.

Usage (depuis la racine du dépôt) :
    python scripts/build_chunks.py

Produit le contrat JSONL attendu par `scripts/index_chunks.py` : chunk_id, text, title, section, url,
source_file. Chaque chunk commence par « titre > section » : le passage reste compréhensible isolément,
et ces mots comptent dans BM25 comme dans l'embedding.
"""

import argparse
import json
import re
from pathlib import Path

BASE_URL = "https://cheatsheetseries.owasp.org/cheatsheets"
MAX_CHARS = 900


def split_sections(markdown: str) -> list[tuple[str, str]]:
    """Liste (titre de section, contenu). Les « # » situés dans un bloc de code ne sont pas des titres."""
    sections: list[tuple[str, list[str]]] = [("Introduction", [])]
    fence = None
    for line in markdown.splitlines():
        marker = re.match(r"\s*(```|~~~)", line)
        if marker:
            fence = None if fence == marker[1] else fence or marker[1]
        heading = None if fence else re.match(r"#{2,6}\s+(.+?)\s*#*$", line)
        if heading:
            sections.append((re.sub(r"[*`]", "", heading[1]), []))
        elif fence or not re.match(r"#\s", line):
            sections[-1][1].append(line)
    return [(name, "\n".join(lines).strip()) for name, lines in sections if "\n".join(lines).strip()]


def split_long(block: str, limit: int) -> list[str]:
    """Coupe un bloc trop long aux fins de ligne ou de phrase, sinon à `limit` caractères."""
    parts = []
    while len(block) > limit:
        window = block[:limit]
        cut = max(window.rfind("\n"), window.rfind(". ") + 1)
        cut = cut if cut > limit // 3 else limit
        parts.append(block[:cut].strip())
        block = block[cut:].strip()
    return [*parts, block] if block else parts


def pack(text: str, limit: int) -> list[str]:
    """Regroupe les paragraphes d'une section tant que la limite n'est pas atteinte."""
    packed: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        for piece in split_long(paragraph.strip(), limit):
            if packed and len(packed[-1]) + len(piece) + 2 <= limit:
                packed[-1] += "\n\n" + piece
            else:
                packed.append(piece)
    return packed


def chunk_document(name: str, markdown: str, limit: int = MAX_CHARS) -> list[dict]:
    stem = Path(name).stem
    title = stem.removesuffix("_Cheat_Sheet").replace("_", " ")
    chunks: list[dict] = []
    for section, content in split_sections(markdown):
        slug = re.sub(r"[^\w\s-]", "", section.lower()).strip().replace(" ", "-")
        anchor = "" if section == "Introduction" else f"#{slug}"
        for piece in pack(content, limit):
            chunks.append(
                {
                    "chunk_id": f"{stem}-{len(chunks) + 1:04d}",
                    "text": f"{title} > {section}\n{piece}",
                    "title": title,
                    "section": section,
                    "url": f"{BASE_URL}/{stem}.html{anchor}",
                    "source_file": Path(name).name,
                }
            )
    return chunks


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw", default="data/raw")
    parser.add_argument("--out", default="data/processed/chunks.jsonl")
    args = parser.parse_args()

    files = sorted(Path(args.raw).glob("*.md"))
    chunks = [c for f in files for c in chunk_document(f.name, f.read_text(encoding="utf-8"))]
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="\n") as handle:
        handle.writelines(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks)
    print(f"{len(files)} documents -> {len(chunks)} chunks dans {out}")


if __name__ == "__main__":
    main()
