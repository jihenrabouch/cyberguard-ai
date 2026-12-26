"""Controle automatique du golden dataset (ne remplace PAS la validation humaine).

Pour chaque triplet, verifie que :
  - les fichiers de 'expected_files' existent dans data/raw ;
  - l'expression 'evidence' apparait dans l'un de ces fichiers (insensible a la casse) ;
  - la structure du triplet est complete.

Utilisation (depuis la racine du projet) :
    python scripts/validate_golden.py
    python scripts/validate_golden.py --golden data/benchmark_golden.json --raw data/raw
"""

import argparse
import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default="data/benchmark_golden.json")
    ap.add_argument("--raw", default="data/raw")
    args = ap.parse_args()

    items = json.loads(Path(args.golden).read_text(encoding="utf-8"))
    raw = Path(args.raw)
    problems = 0
    for it in items:
        issues = []
        for key in ("id", "question", "reference", "expected_files", "type"):
            if key not in it or it[key] in (None, ""):
                if key == "expected_files" and it.get(key) == []:
                    continue
                issues.append(f"champ manquant : {key}")
        files = it.get("expected_files", [])
        if files:
            texts = []
            for fn in files:
                p = raw / fn
                if not p.exists():
                    issues.append(f"fichier absent : {fn}")
                else:
                    texts.append(p.read_text(encoding="utf-8", errors="ignore").lower())
            ev = (it.get("evidence") or "").lower()
            if not ev:
                issues.append("evidence vide")
            elif texts and not any(ev in t for t in texts):
                issues.append(f"evidence introuvable dans les fichiers attendus : '{it['evidence']}'")
        status = "OK " if not issues else "KO "
        problems += bool(issues)
        statut_h = (it.get("validation") or {}).get("statut", "?")
        print(f"{status}{it.get('id', '?'):<5} [{it.get('type', '?'):<18}] validation humaine : {statut_h}")
        for msg in issues:
            print(f"      - {msg}")

    n_valid = sum(1 for it in items if (it.get("validation") or {}).get("statut") == "valide")
    print(f"\n{len(items)} triplets, {problems} avec problemes, {n_valid} valides humainement.")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
