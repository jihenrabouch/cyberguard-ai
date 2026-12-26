"""Compare la recherche dense seule au pipeline hybride + reranker (flash-audit H3).

Exemples (depuis la racine du projet) :
    python scripts/compare_dense_vs_hybrid.py "Why use a salt for passwords?"
    python scripts/compare_dense_vs_hybrid.py "Why use a salt?" --expected Password_Storage_Cheat_Sheet.md
    python scripts/compare_dense_vs_hybrid.py --questions data/eval/questions.example.jsonl

Avec --questions (JSONL : question, expected_files), le script repere les
questions "sauvees" : bon document PAS en rang 1 en dense seul, mais en rang 1
apres RRF + reranker. C'est le cas a montrer pendant l'audit.
Aucun LLM n'est utilise ici.
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from app.services.rag_engine import RAGEngine  # noqa: E402


def rank_of(hits, expected):
    for i, h in enumerate(hits, 1):
        if h["source_file"] in expected:
            return i
    return None


def show_table(res):
    print(f"\nQuestion : {res['query']}")
    print(f"{'Rang':<5}| {'Dense seul (chunk)':<46}| {'cosine':<7}| {'Apres reranker (chunk)':<46}| cross")
    print("-" * 118)
    dense, final = res["dense_only"], res["final"]
    for i in range(max(len(dense), len(final))):
        d = dense[i] if i < len(dense) else None
        f = final[i] if i < len(final) else None
        print(
            f"{i + 1:<5}| {(d['chunk_id'] if d else '-')[:45]:<46}| "
            f"{(format(d['dense_score'], '.3f') if d else '-'):<7}| "
            f"{(f['chunk_id'] if f else '-')[:45]:<46}| "
            f"{(format(f['rerank_score'], '.3f') if f else '-')}"
        )
    t = res["timings_ms"]
    print(
        f"Latences (ms) : encode {t['encode_ms']:.0f} | dense {t['dense_ms']:.0f} | bm25 {t['bm25_ms']:.0f} | "
        f"rrf {t['rrf_ms']:.1f} | rerank {t['rerank_ms']:.0f} | total retrieval {t['retrieval_total_ms']:.0f}"
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?", help="question a tester")
    ap.add_argument("--expected", nargs="*", default=[], help="fichier(s) source attendu(s)")
    ap.add_argument("--questions", help="fichier JSONL (question, expected_files)")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--out", help="sauvegarde JSON des resultats")
    args = ap.parse_args()

    if not args.question and not args.questions:
        ap.error("donne une question ou --questions")

    items = []
    if args.question:
        items.append({"id": "cli", "question": args.question, "expected_files": args.expected})
    if args.questions:
        with open(args.questions, encoding="utf-8") as f:
            items += [json.loads(line) for line in f if line.strip()]

    engine = RAGEngine()
    summary, dump = [], []
    for it in items:
        res = engine.retrieve(it["question"], top_k=args.top)
        show_table(res)
        exp = it.get("expected_files") or []
        if exp:
            r_dense = rank_of(res["dense_only"], exp)
            r_final = rank_of(res["final"], exp)
            if r_final == 1 and r_dense != 1:
                status = "SAUVEE (rerank rétablit le bon doc en rang 1)"
            elif r_final == 1:
                status = "OK (déjà rang 1 en dense)"
            elif r_final and r_dense and r_final > r_dense:
                status = "REGRESSION"
            else:
                status = "bon doc hors rang 1"
            print(f"Attendu : {exp} | rang dense = {r_dense} | rang final = {r_final} -> {status}")
        else:
            r_dense = r_final = None
            status = "hors corpus"
            top = res["final"][0]["rerank_score"] if res["final"] else None
            print(f"Hors corpus : score cross-encoder du rang 1 = {top}")
        summary.append((it.get("id", "-"), r_dense, r_final, status))
        dump.append(
            {
                "id": it.get("id"),
                "question": it["question"],
                "status": status,
                "rank_dense": r_dense,
                "rank_final": r_final,
                "dense_only": res["dense_only"],
                "final": res["final"],
                "timings_ms": res["timings_ms"],
            }
        )

    if len(summary) > 1:
        print("\n=== RESUME ===")
        print(f"{'ID':<8}{'rang dense':<12}{'rang final':<12}statut")
        for sid, rd, rf, st in summary:
            print(f"{str(sid):<8}{str(rd):<12}{str(rf):<12}{st}")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(dump, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nResultats enregistrés dans {args.out}")


if __name__ == "__main__":
    main()
