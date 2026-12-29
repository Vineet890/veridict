"""Reproducible retrieval ablation on the tune split ONLY (never tunes on held_out).

Usage:
    uv run python scripts/ablate_retrieval.py
"""

from __future__ import annotations

import json
from collections import defaultdict

from dotenv import load_dotenv

from packages.core.config import DATA_DIR
from packages.db.search import fuse_rrf, lexical_search, vector_search

load_dotenv()


def _label(h: dict) -> str:
    return f"{h['source_id']}#chunk-{h['chunk_index']}"


def run_ablation() -> None:
    data = json.loads((DATA_DIR / "eval_splits.json").read_text(encoding="utf-8"))
    tune = data.get("tune", [])
    configs = [
        ("vector_only_20", 20, "vector"),
        ("lexical_only_20", 20, "lexical"),
        ("hybrid_rrf_20", 20, "hybrid"),
        ("hybrid_rrf_40", 40, "hybrid"),
    ]
    results: dict[str, list[float]] = defaultdict(list)
    mrrs: dict[str, list[float]] = defaultdict(list)

    for case in tune:
        exp = set(case.get("expected_evidence_ids") or [])
        if not exp:
            continue
        tickers = case.get("expected_tickers") or []
        ticker = tickers[0] if len(tickers) == 1 else None
        q = case["headline"]
        for name, cand, mode in configs:
            if mode == "vector":
                hits = vector_search(q, limit=3, ticker=ticker)
            elif mode == "lexical":
                hits = lexical_search(q, limit=3, ticker=ticker)
            else:
                v = vector_search(q, limit=cand, ticker=ticker)
                lx = lexical_search(q, limit=cand, ticker=ticker)
                hits = fuse_rrf(v, lx, top_k=3)
            got = [_label(h) for h in hits]
            results[name].append(len(set(got) & exp) / len(exp))
            rr = 0.0
            for rank, cid in enumerate(got, start=1):
                if cid in exp:
                    rr = 1.0 / rank
                    break
            mrrs[name].append(rr)

    print(f"Tune split labeled cases: {len(results['hybrid_rrf_20'])}")
    print(f"{'Config':<20} {'Recall@3':>10} {'MRR@3':>10}")
    for name, _, _ in configs:
        r3 = sum(results[name]) / max(1, len(results[name]))
        m = sum(mrrs[name]) / max(1, len(mrrs[name]))
        print(f"{name:<20} {r3:>10.4f} {m:>10.4f}")


if __name__ == "__main__":
    run_ablation()
