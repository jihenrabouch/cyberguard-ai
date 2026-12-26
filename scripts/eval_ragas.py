"""Evaluation Ragas du moteur RAG, 100 % locale : Qwen (Ollama) genere ET juge.

Metriques (ragas 0.4.4) :
  - Faithfulness     : la reponse ne contient que des faits presents dans le contexte
  - Answer Relevance : la reponse repond bien a la question
  - Context Recall   : le contexte recupere couvre la reponse de reference

Les questions "hors-corpus" (expected_files vide) ne passent pas par Ragas :
on verifie seulement que le systeme s'abstient.

Prerequis : pip install -r scripts/requirements-eval.txt, Qdrant indexe, Ollama lance.

Exemples (depuis la racine du projet) :
    python scripts/eval_ragas.py --ids g01 g07 g09
    python scripts/eval_ragas.py                              # les 17 questions

Variable optionnelle :
    JUDGE_MODEL    modele Ollama JUGE de Ragas (defaut : qwen3.5:4b, le meme que le generateur)

Limite a garder en tete : un juge de 4 milliards de parametres est moins fiable qu'un grand modele, et il
note ici ses propres reponses. Un juge plus gros et different donne des scores plus credibles.
"""

import argparse
import json
import math
import os
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore")

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ABSTENTION_MARKERS = (
    "i cannot find this information",
    "je ne trouve pas cette information",
    "je ne trouve pas d'information",
)
THRESHOLDS = {"faithfulness": 0.85, "answer_relevancy": 0.80, "context_recall": 0.80}


def nanmean(values):
    vals = [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    return sum(vals) / len(vals) if vals else float("nan")


def fmt(v, nd=3):
    return "NaN" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.{nd}f}"


def build_judge(engine, judge_model):
    """Juge Qwen via l'API compatible OpenAI d'Ollama ; embeddings BGE-M3 du moteur."""
    from langchain_core.embeddings import Embeddings
    from langchain_openai import ChatOpenAI
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper

    class OllamaEmbeddings(Embeddings):
        model = engine.embedder.model  # Ragas lit cet attribut

        def embed_documents(self, texts):
            return engine.embedder(texts)

        def embed_query(self, text):
            return engine.embedder([text])[0]

    llm = ChatOpenAI(
        model=judge_model,
        base_url=f"{engine.settings.ollama_base_url}/v1",
        api_key="ollama",  # ignoree par Ollama, mais exigee par le client
        temperature=0,
        timeout=120,
        # Qwen 3.x : sans la phase de reflexion, qui multiplie la duree d'un jugement
        extra_body={"reasoning_effort": "none"},
    )
    try:
        llm.invoke("Reply with the single word OK.")
    except Exception as exc:
        raise SystemExit(f"Juge '{judge_model}' inutilisable : {str(exc)[:300]}") from exc
    print(f"Juge '{judge_model}' operationnel.")
    # bypass_n : Ollama ne renvoie qu'un candidat par appel
    return LangchainLLMWrapper(llm, bypass_n=True), LangchainEmbeddingsWrapper(OllamaEmbeddings())


def run(
    items,
    engine,
    ragas_llm,
    ragas_emb,
    workers=1,
    strictness=1,
    metrics_wanted=None,
    timeout=90,
    cache_path=None,
    reuse=False,
):
    from ragas import EvaluationDataset, evaluate
    from ragas.metrics import Faithfulness, LLMContextRecall, ResponseRelevancy
    from ragas.run_config import RunConfig

    in_corpus = [it for it in items if it.get("expected_files")]
    off_corpus = [it for it in items if not it.get("expected_files")]

    # 1) Generation des reponses par le RAG (retrieval + Qwen), avec latences
    cache = {}
    if cache_path and Path(cache_path).exists():
        cache = json.loads(Path(cache_path).read_text(encoding="utf-8"))
    rows, meta = [], []
    for k, it in enumerate(in_corpus, 1):
        print(f"[{k}/{len(in_corpus)}] {it['id']} : {it['question']}")
        if reuse and it["id"] in cache and cache[it["id"]]["row"]["user_input"] == it["question"]:
            print("   (reponse reutilisee depuis le cache, aucun appel LLM)")
            rows.append(cache[it["id"]]["row"])
            meta.append(cache[it["id"]]["meta"])
            continue
        res = engine.ask(it["question"])
        t = res["timings_ms"]
        rows.append(
            {
                "user_input": it["question"],
                "retrieved_contexts": res["contexts"],
                "response": res["answer"],
                "reference": it["reference"],
            }
        )
        meta.append(
            {
                "id": it["id"],
                "e2e_ms": t["retrieval_total_ms"] + t["generation_ms"],
                "timings_ms": t,
                "avant_affichage_ms": t["total_before_display_ms"],
                "ttft_ms": t["ttft_ms"],
                "top_sources": [h["source_file"] for h in res["final"]],
            }
        )
        if cache_path:
            cache[it["id"]] = {"row": rows[-1], "meta": meta[-1]}
            Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
            Path(cache_path).write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")

    # 2) Abstention sur les questions hors corpus
    abst = []
    for it in off_corpus:
        res = engine.ask(it["question"])
        ok = any(m in res["answer"].lower() for m in ABSTENTION_MARKERS)
        abst.append({"id": it["id"], "question": it["question"], "abstention": ok, "answer": res["answer"]})
        print(f"[hors corpus] {it['id']} abstention = {ok}")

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
    calls = len(rows) * (
        (2 if "faithfulness" in wanted else 0)
        + (strictness if "relevancy" in wanted else 0)
        + (1 if "recall" in wanted else 0)
    )
    if rows:
        print(f"\nEvaluation Ragas en cours : environ {calls} appels au juge")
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
    for it, m, s in zip(in_corpus, meta, scores, strict=False):
        print(
            f"{it['id']:<5}{fmt(s.get('faithfulness')):>8}{fmt(s.get('answer_relevancy')):>8}"
            f"{fmt(s.get('context_recall')):>8}{m['e2e_ms']:>10.0f}{m['ttft_ms']:>11.0f}"
        )

    means = {k: nanmean([s.get(k) for s in scores]) for k in THRESHOLDS}
    mean_e2e = nanmean([m["e2e_ms"] for m in meta])
    print(
        f"{'MOY.':<5}{fmt(means['faithfulness']):>8}{fmt(means['answer_relevancy']):>8}"
        f"{fmt(means['context_recall']):>8}{mean_e2e:>10.0f}"
    )
    for k, thr in THRESHOLDS.items():
        v = means[k]
        flag = "n/a (NaN)" if math.isnan(v) else ("OK" if v >= thr else "SOUS LE SEUIL")
        print(f"  {k:<18} seuil {thr:.2f} -> {flag}")
    n_nan = sum(1 for s in scores for v in s.values() if isinstance(v, float) and math.isnan(v))
    if n_nan:
        print(
            f"\nATTENTION : {n_nan} score(s) NaN = le juge n'a pas rendu de reponse exploitable "
            "(JSON invalide ou delai depasse). Ne l'interprete pas comme un 0."
        )

    if abst:
        print("\n=== ABSTENTION (hors corpus) ===")
        for a in abst:
            print(
                f"{a['id']}: {'OK, s abstient' if a['abstention'] else 'HALLUCINATION POSSIBLE'}"
                f" -> {a['answer'][:120]!r}"
            )

    print("\n=== LIGNES A COLLER DANS LA FICHE (section 3) ===")
    for i, (it, m, s) in enumerate(zip(in_corpus, meta, scores, strict=False), 1):
        q = it["question"].replace("|", "/")
        print(
            f"| Q{i} ({it['id']}) | {q} | {fmt(s.get('faithfulness'), 2)} | {fmt(s.get('answer_relevancy'), 2)} "
            f"| {fmt(s.get('context_recall'), 2)} | {m['e2e_ms']:.0f} |"
        )
    print(
        f"| MOYENNE | Score global | {fmt(means['faithfulness'], 2)} | {fmt(means['answer_relevancy'], 2)} "
        f"| {fmt(means['context_recall'], 2)} | {mean_e2e:.0f} |"
    )

    out = {
        "means": means,
        "mean_e2e_ms": mean_e2e,
        "questions": [
            {"id": it["id"], "question": it["question"], "response": r["response"], "scores": s, **m}
            for it, r, m, s in zip(in_corpus, rows, meta, scores, strict=False)
        ],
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
    ap.add_argument("--out", default="data/processed/ragas_results.json")
    ap.add_argument(
        "--metrics", nargs="*", choices=["faithfulness", "relevancy", "recall"], help="sous-ensemble de metriques "
    )
    ap.add_argument(
        "--cache",
        default="data/processed/ragas_answers.json",
        help="fichier ou sont gardees les reponses generees (evite de regenerer)",
    )
    ap.add_argument(
        "--reuse-answers", action="store_true", help="reutilise les reponses du cache au lieu de les regenerer"
    )
    ap.add_argument("--timeout", type=int, default=180, help="delai max (s) par appel du juge")
    ap.add_argument(
        "--strictness",
        type=int,
        default=1,
        help="nombre de questions generees pour Answer Relevance (1 = 1 seul appel)",
    )
    args = ap.parse_args()

    items = json.loads(Path(args.golden).read_text(encoding="utf-8"))
    if args.ids:
        items = [it for it in items if it["id"] in args.ids]
    if args.limit:
        inc = [it for it in items if it.get("expected_files")][: args.limit]
        items = inc + [it for it in items if not it.get("expected_files")][:1]

    from app.services.rag_engine import RAGEngine

    engine = RAGEngine()
    ragas_llm, ragas_emb = build_judge(engine, os.getenv("JUDGE_MODEL", "qwen3.5:4b"))
    report(
        *run(
            items,
            engine,
            ragas_llm,
            ragas_emb,
            strictness=args.strictness,
            metrics_wanted=args.metrics,
            timeout=args.timeout,
            cache_path=args.cache,
            reuse=args.reuse_answers,
        ),
        out_path=args.out,
    )


if __name__ == "__main__":
    main()
