"""Cross-Encoder bge-reranker-base quantifié (ONNX int8), exécuté sur CPU sans PyTorch.

PyTorch pèse à lui seul plus que la limite de 350 Mo de l'image backend ; onnxruntime tient en quelques
dizaines de Mo. Les poids (≈ 280 Mo) restent hors de l'image : voir `scripts/download_reranker.py`.
"""

from pathlib import Path

MODEL_FILE = "model_int8.onnx"
MAX_TOKENS = 512


class OnnxReranker:
    """Callable : (question, passages) -> un score de pertinence entre 0 et 1 par passage."""

    def __init__(self, model_dir, threads: int = 4):
        import onnxruntime as ort
        from tokenizers import Padding, Tokenizer, Truncation

        ort.disable_telemetry_events()
        model_dir = Path(model_dir)
        tokenizer = Tokenizer.from_file(str(model_dir / "tokenizer.json"))
        tokenizer.truncation = Truncation(max_length=MAX_TOKENS, strategy="only_second")  # jamais la question
        tokenizer.padding = Padding(pad_id=1, pad_token="<pad>")
        self.tokenizer = tokenizer.compile()
        options = ort.SessionOptions()
        options.intra_op_num_threads = threads
        self.session = ort.InferenceSession(
            str(model_dir / MODEL_FILE), sess_options=options, providers=["CPUExecutionProvider"]
        )

    def __call__(self, query: str, texts: list[str]) -> list[float]:
        import numpy as np

        encoded = self.tokenizer.encode_batch([(query, text) for text in texts])
        logits = self.session.run(
            None,
            {
                "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
            },
        )[0]
        return (1 / (1 + np.exp(-np.asarray(logits, dtype=np.float64).reshape(-1)))).tolist()


def rerank(reranker, query: str, docs: list[dict], top: int) -> list[dict]:
    if not docs:
        return []
    scores = reranker(query, [d["text"] for d in docs])
    scored = [{**d, "rerank_score": float(s)} for d, s in zip(docs, scores, strict=True)]
    return sorted(scored, key=lambda d: d["rerank_score"], reverse=True)[:top]
