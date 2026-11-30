"""Evaluation Ragas du moteur RAG (Seance 3) avec Gemini comme juge.

Metriques (ragas 0.4.4) :
  - Faithfulness     : la reponse ne contient que des faits presents dans le contexte
  - Answer Relevance : la reponse repond bien a la question
  - Context Recall   : le contexte recupere couvre la reponse de reference

Les questions "hors-corpus" (expected_files vide) ne passent pas par Ragas :
on verifie seulement que le systeme s'abstient.

Prerequis :
    pip install langchain-google-genai
    export GEMINI_API_KEY="..."            (cle Google AI Studio)

Exemples (depuis la racine du projet) :
    python scripts/eval_ragas.py --ids g01 g07 g09          # 3 questions
    python scripts/eval_ragas.py --limit 5
    python scripts/eval_ragas.py                              # tout (attention aux quotas gratuits)

Variables optionnelles :
    GEMINI_MODEL   modele qui GENERE la reponse du RAG  (defaut gemini-3.5-flash-lite)
    JUDGE_MODEL    modele JUGE de Ragas                 (defaut gemini-3.5-flash)
"""
import argparse
import json
import math
import os
import sys
import time
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore")

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ABSTENTION_MARKERS = ("i cannot find this information", "je ne trouve pas cette information")
THRESHOLDS = {"faithfulness": 0.85, "answer_relevancy": 0.80, "context_recall": 0.80}


def nanmean(values):
    vals = [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    return sum(vals) / len(vals) if vals else float("nan")


def fmt(v, nd=3):
    return "NaN" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.{nd}f}"


def build_judge(engine, judge_model, rpm=10):
    """Juge Gemini (langchain) + embeddings locaux (ceux du moteur, sans appel d'API)."""
    from langchain_core.embeddings import Embeddings
    from langchain_google_genai import ChatGoogleGenerativeAI
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper

    class LocalEmbeddings(Embeddings):
        def __init__(self, encoder, name="all-MiniLM-L6-v2"):
            # Ragas lit l'attribut 'model' et exige une CHAINE (nom du modele) ;
            # l'objet SentenceTransformer est donc range dans 'encoder'.
            self.encoder = encoder
            self.model = name

        def embed_documents(self, texts):
            return self.encoder.encode(texts, normalize_embeddings=True).tolist()

        def embed_query(self, text):
            return self.encoder.encode(text, normalize_embeddings=True).tolist()

    key = os.getenv("GEMINI_API_KEY")
    if not key:
        raise SystemExit("GEMINI_API_KEY absente de l'environnement.")
    # max_retries=1 / timeout=60 : par defaut le client reessaie 6 fois en silence apres un 429,
    # ce qui donne l'impression que le script est bloque.
    # Limiteur de debit : les modeles gratuits sont plafonnes en requetes/minute (5 a 15 selon le modele).
    from langchain_core.rate_limiters import InMemoryRateLimiter
    limiter = InMemoryRateLimiter(requests_per_second=max(rpm, 1) / 60.0, check_every_n_seconds=0.1,
                                  max_bucket_size=1)
    llm = ChatGoogleGenerativeAI(model=judge_model, google_api_key=key, temperature=0,
                                 max_retries=1, timeout=60, rate_limiter=limiter)
    # Test rapide du juge AVANT de lancer l'evaluation (1 appel) : echoue vite avec un message clair.
    t0 = time.perf_counter()
    try:
        llm.invoke("Reply with the single word OK.")
        print(f"Juge '{judge_model}' operationnel ({(time.perf_counter() - t0) * 1000:.0f} ms).")
    except Exception as exc:
        raise SystemExit(f"Juge '{judge_model}' inutilisable : {str(exc)[:400]}\n"
                         "-> essaie un autre modele (export JUDGE_MODEL=...) ou attends la remise a zero du quota.")
    # bypass_n : Gemini refuse plusieurs candidats par appel (erreur 400 'Multiple candidates')
    return LangchainLLMWrapper(llm, bypass_n=True), LangchainEmbeddingsWrapper(LocalEmbeddings(engine.embedder))


def run(items, engine, ragas_llm, ragas_emb, sleep_s=4.0, workers=1, strictness=1, metrics_wanted=None,
        timeout=90, cache_path=None, reuse=False):
    from ragas import EvaluationDataset, evaluate
    from ragas.metrics import Faithfulness, LLMContextRecall, ResponseRelevancy
    from ragas.run_config import RunConfig

    in_corpus = [it for it in items if it.get("expected_files")]
    off_corpus = [it for it in items if not it.get("expected_files")]

    # 1) Generation des reponses par le RAG (retrieval + Gemini), avec latences
    cache = {}
    if cache_path and Path(cache_path).exists():
        cache = json.loads(Path(cache_path).read_text(encoding="utf-8"))
    rows, meta = [], []
    for k, it in enumerate(in_corpus, 1):
        print(f"[{k}/{len(in_corpus)}] {it['id']} : {it['question']}")
        if reuse and it["id"] in cache and cache[it["id"]]["row"]["user_input"] == it["question"]:
            print("   (reponse reutilisee depuis le cache, aucun appel Gemini)")
            rows.append(cache[it["id"]]["row"])
            meta.append(cache[it["id"]]["meta"])
            continue
        res = engine.ask(it["question"])
        t = res["timings_ms"]
        rows.append({
            "user_input": it["question"],
            "retrieved_contexts": res["contexts"],
            "response": res["answer"],
            "reference": it["reference"],
        })
        meta.append({
            "id": it["id"],
            "e2e_ms": t["retrieval_total_ms"] + t["generation_ms"],
            "avant_affichage_ms": t["total_before_display_ms"],
            "ttft_ms": t["ttft_ms"],
            "top_sources": [h["source"] for h in res["final"]],
        })
        if cache_path:
            cache[it["id"]] = {"row": rows[-1], "meta": meta[-1]}
            Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
            Path(cache_path).write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
        time.sleep(sleep_s)  # respecte le quota gratuit

    # 2) Abstention sur les questions hors corpus
    abst = []
    for it in off_corpus:
        res = engine.ask(it["question"])
        ok = any(m in res["answer"].lower() for m in ABSTENTION_MARKERS)
        abst.append({"id": it["id"], "question": it["question"], "abstention": ok, "answer": res["answer"]})
        print(f"[hors corpus] {it['id']} abstention = {ok}")
        time.sleep(sleep_s)

    # 3) Evaluation Ragas
    scores = [{} for _ in rows]
    wanted = metrics_wanted or ["faithfulness", "relevancy", "recall"]
    chosen = []
    if "faithfulness" in wanted:
        chosen.append(Faithfulness())
    if "relevancy" in wanted:
        chosen.append(ResponseRelevancy(strictness=strictness))
    if "recall" in wanted:
        chosen.append(LLMContextRecall())
    calls = len(rows) * ((2 if "faithfulness" in wanted else 0) + (strictness if "relevancy" in wanted else 0)
                         + (1 if "recall" in wanted else 0))
    if rows:
        print(f"\nAppels estimes au juge Gemini : environ {calls} (quota gratuit : verifie ta limite par jour et par modele)")
        print("\nEvaluation Ragas en cours (le juge Gemini fait plusieurs appels par question)...")
        result = evaluate(
            EvaluationDataset.from_list(rows),
            metrics=chosen,
            llm=ragas_llm,
            embeddings=ragas_emb,
            run_config=RunConfig(max_workers=workers, timeout=timeout, max_retries=2),
            show_progress=True,
            raise_exceptions=False,
        )
        df = result.to_pandas()
        for i in range(len(rows)):
            scores[i] = {m: (float(df.iloc[i][m]) if m in df.columns else float("nan")) for m in THRESHOLDS}

    return in_corpus, rows, meta, scores, abst


def report(in_corpus, rows, meta, scores, abst, out_path):
    print("\n=== RESULTATS PAR QUESTION ===")
    print(f"{'ID':<5}{'Faith.':>8}{'Relev.':>8}{'Recall':>8}{'E2E (ms)':>10}{'TTFT (ms)':>11}")
    for it, m, s in zip(in_corpus, meta, scores):
        print(f"{it['id']:<5}{fmt(s.get('faithfulness')):>8}{fmt(s.get('answer_relevancy')):>8}"
              f"{fmt(s.get('context_recall')):>8}{m['e2e_ms']:>10.0f}{m['ttft_ms']:>11.0f}")

    means = {k: nanmean([s.get(k) for s in scores]) for k in THRESHOLDS}
    mean_e2e = nanmean([m["e2e_ms"] for m in meta])
    print(f"{'MOY.':<5}{fmt(means['faithfulness']):>8}{fmt(means['answer_relevancy']):>8}"
          f"{fmt(means['context_recall']):>8}{mean_e2e:>10.0f}")
    for k, thr in THRESHOLDS.items():
        v = means[k]
        flag = "n/a (NaN)" if math.isnan(v) else ("OK" if v >= thr else "SOUS LE SEUIL")
        print(f"  {k:<18} seuil {thr:.2f} -> {flag}")
    n_nan = sum(1 for s in scores for v in s.values() if isinstance(v, float) and math.isnan(v))
    if n_nan:
        print(f"\nATTENTION : {n_nan} score(s) NaN = le juge n'a pas rendu de reponse exploitable "
              "(quota 429 = limite journaliere du plan gratuit, ou JSON invalide). Ne l'interprete pas comme un 0.")

    if abst:
        print("\n=== ABSTENTION (hors corpus) ===")
        for a in abst:
            print(f"{a['id']}: {'OK, s abstient' if a['abstention'] else 'HALLUCINATION POSSIBLE'} -> {a['answer'][:120]!r}")

    print("\n=== LIGNES A COLLER DANS LA FICHE (section 3) ===")
    for i, (it, m, s) in enumerate(zip(in_corpus, meta, scores), 1):
        q = it["question"].replace("|", "/")
        print(f"| Q{i} ({it['id']}) | {q} | {fmt(s.get('faithfulness'), 2)} | {fmt(s.get('answer_relevancy'), 2)} "
              f"| {fmt(s.get('context_recall'), 2)} | {m['e2e_ms']:.0f} |")
    print(f"| MOYENNE | Score global | {fmt(means['faithfulness'], 2)} | {fmt(means['answer_relevancy'], 2)} "
          f"| {fmt(means['context_recall'], 2)} | {mean_e2e:.0f} |")

    out = {
        "means": means, "mean_e2e_ms": mean_e2e,
        "questions": [{"id": it["id"], "question": it["question"], "response": r["response"],
                       "scores": s, **m} for it, r, m, s in zip(in_corpus, rows, meta, scores)],
        "abstention": abst,
    }
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nResultats enregistres dans {out_path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--golden", default="data/benchmark_golden.json")
    ap.add_argument("--ids", nargs="*", help="ne tester que ces identifiants (ex. g01 g07)")
    ap.add_argument("--limit", type=int, help="nombre max de questions (dans le corpus)")
    ap.add_argument("--sleep", type=float, default=4.0, help="pause entre questions (quota gratuit)")
    ap.add_argument("--out", default="data/processed/ragas_results.json")
    ap.add_argument("--metrics", nargs="*", choices=["faithfulness", "relevancy", "recall"],
                    help="sous-ensemble de metriques (economise le quota du juge)")
    ap.add_argument("--cache", default="data/processed/ragas_answers.json",
                    help="fichier ou sont gardees les reponses generees (evite de regenerer)")
    ap.add_argument("--reuse-answers", action="store_true",
                    help="reutilise les reponses du cache au lieu d'appeler Gemini pour les regenerer")
    ap.add_argument("--rpm", type=int, default=10,
                    help="requetes/minute max vers le juge (flash-lite : 15 autorises, flash : 5)")
    ap.add_argument("--timeout", type=int, default=90, help="delai max (s) par appel du juge")
    ap.add_argument("--strictness", type=int, default=1,
                    help="nombre de questions generees pour Answer Relevance (1 = 1 seul appel)")
    args = ap.parse_args()

    items = json.loads(Path(args.golden).read_text(encoding="utf-8"))
    if args.ids:
        items = [it for it in items if it["id"] in args.ids]
    if args.limit:
        inc = [it for it in items if it.get("expected_files")][: args.limit]
        items = inc + [it for it in items if not it.get("expected_files")][:1]

    from app.services.rag_engine import RAGEngine
    engine = RAGEngine()
    ragas_llm, ragas_emb = build_judge(engine, os.getenv("JUDGE_MODEL", "gemini-3.5-flash"), rpm=args.rpm)
    report(*run(items, engine, ragas_llm, ragas_emb, sleep_s=args.sleep,
                strictness=args.strictness, metrics_wanted=args.metrics, timeout=args.timeout,
                cache_path=args.cache, reuse=args.reuse_answers), out_path=args.out)


if __name__ == "__main__":
    main()
