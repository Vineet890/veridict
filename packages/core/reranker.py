"""Lazy, CPU-bounded cross-encoder reranker."""

from __future__ import annotations

from typing import Any

from packages.core.config import get_settings
from packages.core.ml_runtime import configure_ml_runtime, ml_inference_slot

RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"

_reranker: Any | None = None


def is_loaded() -> bool:
    return _reranker is not None


def get_reranker() -> Any:
    global _reranker
    if _reranker is None:
        configure_ml_runtime()
        from sentence_transformers import CrossEncoder

        rev = get_settings().reranker_model_revision
        _reranker = CrossEncoder(RERANKER_MODEL, revision=rev if rev and rev != "main" else None)
    return _reranker


def rerank(
    query: str,
    hits: list[dict],
    top_k: int = 3,
    min_score: float | None = None,
) -> list[dict]:
    if not hits:
        return []
    cfg = get_settings()
    pool_limit = cfg.rerank_pool_size
    threshold = cfg.rerank_min_score if min_score is None else min_score
    bounded = hits[:pool_limit]
    pairs = [(query, hit["content"]) for hit in bounded]

    with ml_inference_slot():
        scores = get_reranker().predict(pairs, show_progress_bar=False)

    scored = [
        {**hit, "rerank_score": float(score)}
        for hit, score in zip(bounded, scores)
        if float(score) >= threshold
    ]
    scored.sort(key=lambda hit: hit["rerank_score"], reverse=True)
    return scored[:top_k]
