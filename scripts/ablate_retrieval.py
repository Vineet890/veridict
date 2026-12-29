"""Reproducible retrieval diagnostics & ablation on the tune split ONLY (final.md §7).

Measures Recall@1/3/5/10, MRR, hit rate, candidate recall (@20/@40), reranking
before/after, latency (ms), average relevant chunks per query, and theoretical
maximum Recall@K given multi-label annotations. Never tunes on held_out.
"""

from __future__ import annotations

import json
import time

from dotenv import load_dotenv

from packages.core.config import DATA_DIR
from packages.core.reranker import rerank
from packages.db.search import fuse_rrf, lexical_search, vector_search

load_dotenv()


def _label(h: dict) -> str:
    return f"{h['source_id']}#chunk-{h['chunk_index']}"


def _score_list(got: list[str], exp: set[str], ks: tuple[int, ...] = (1, 3, 5, 10)) -> dict[str, float]:
    out: dict[str, float] = {}
    for k in ks:
        top = set(got[:k])
        out[f"r@{k}"] = len(top & exp) / len(exp)
        out[f"hit@{k}"] = 1.0 if (top & exp) else 0.0
    rr = 0.0
    for rank, cid in enumerate(got[:10], start=1):
        if cid in exp:
            rr = 1.0 / rank
            break
    out["mrr@10"] = rr
    return out


def run_ablation(split_name: str = "tune", *, skip_rerank: bool = False) -> None:
    data = json.loads((DATA_DIR / "eval_splits.json").read_text(encoding="utf-8"))
    tune = [c for c in data.get(split_name, []) if c.get("expected_evidence_ids")]
    rel_counts = [len(set(c["expected_evidence_ids"])) for c in tune]

    print(f"Split={split_name} labeled cases: {len(tune)}")
    print(f"Avg relevant chunks/query: {sum(rel_counts) / max(1, len(rel_counts)):.2f} (min={min(rel_counts)}, max={max(rel_counts)})")
    for k in (1, 3, 5, 10):
        max_r = sum(min(k, n) / n for n in rel_counts) / max(1, len(rel_counts))
        print(f"Theoretical max Recall@{k}: {max_r:.4f}")

    buckets: dict[str, list[dict[str, float]]] = {
        "vector_only": [],
        "lexical_only": [],
        "hybrid_rrf_20": [],
        "hybrid_rrf_40": [],
    }
    if not skip_rerank:
        buckets["hybrid_rrf_20_rerank"] = []
    latencies: dict[str, list[float]] = {k: [] for k in buckets}
    cand_recall_20: list[float] = []
    cand_recall_40: list[float] = []

    for case in tune:
        exp = set(case["expected_evidence_ids"])
        tickers = case.get("expected_tickers") or []
        ticker = tickers[0] if len(tickers) == 1 else None
        q = case["headline"]

        t0 = time.perf_counter()
        v20 = vector_search(q, limit=20, ticker=ticker)
        latencies["vector_only"].append((time.perf_counter() - t0) * 1000)
        buckets["vector_only"].append(_score_list([_label(h) for h in v20], exp))

        t0 = time.perf_counter()
        l20 = lexical_search(q, limit=20, ticker=ticker)
        latencies["lexical_only"].append((time.perf_counter() - t0) * 1000)
        buckets["lexical_only"].append(_score_list([_label(h) for h in l20], exp))

        pool20 = {_label(h) for h in v20} | {_label(h) for h in l20}
        cand_recall_20.append(len(pool20 & exp) / len(exp))

        t0 = time.perf_counter()
        h20 = fuse_rrf(v20, l20, top_k=20)
        latencies["hybrid_rrf_20"].append((time.perf_counter() - t0) * 1000)
        buckets["hybrid_rrf_20"].append(_score_list([_label(h) for h in h20], exp))

        if not skip_rerank:
            t0 = time.perf_counter()
            rr20 = rerank(q, h20, top_k=10, min_score=None)
            latencies["hybrid_rrf_20_rerank"].append((time.perf_counter() - t0) * 1000)
            buckets["hybrid_rrf_20_rerank"].append(_score_list([_label(h) for h in rr20], exp))

        t0 = time.perf_counter()
        v40 = vector_search(q, limit=40, ticker=ticker)
        l40 = lexical_search(q, limit=40, ticker=ticker)
        h40 = fuse_rrf(v40, l40, top_k=20)
        latencies["hybrid_rrf_40"].append((time.perf_counter() - t0) * 1000)
        buckets["hybrid_rrf_40"].append(_score_list([_label(h) for h in h40], exp))
        pool40 = {_label(h) for h in v40} | {_label(h) for h in l40}
        cand_recall_40.append(len(pool40 & exp) / len(exp))

    print(f"Candidate recall (union @20): {sum(cand_recall_20) / len(cand_recall_20):.4f}")
    print(f"Candidate recall (union @40): {sum(cand_recall_40) / len(cand_recall_40):.4f}")
    print(f"\n{'Config':<22} {'R@1':>7} {'R@3':>7} {'R@5':>7} {'R@10':>7} {'Hit@3':>7} {'MRR@10':>7} {'Avg ms':>8}")
    for name, rows in buckets.items():
        n = max(1, len(rows))
        print(
            f"{name:<22} "
            f"{sum(r['r@1'] for r in rows)/n:>7.4f} "
            f"{sum(r['r@3'] for r in rows)/n:>7.4f} "
            f"{sum(r['r@5'] for r in rows)/n:>7.4f} "
            f"{sum(r['r@10'] for r in rows)/n:>7.4f} "
            f"{sum(r['hit@3'] for r in rows)/n:>7.4f} "
            f"{sum(r['mrr@10'] for r in rows)/n:>7.4f} "
            f"{sum(latencies[name])/n:>8.1f}"
        )


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=("tune", "held_out"), default="tune")
    ap.add_argument("--skip-rerank", action="store_true", default=False)
    ns = ap.parse_args()
    run_ablation(ns.split, skip_rerank=ns.skip_rerank)
