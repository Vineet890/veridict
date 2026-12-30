"""Read-only ablation: rank child spans, return unchanged SEC parent evidence."""

from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter, defaultdict
from math import log
from statistics import mean

from dotenv import load_dotenv

from packages.db.connection import pooled_connection
from packages.db.search import build_or_tsquery, fuse_rrf, lexical_search, vector_search
from scripts.ablate_retrieval import _label, _score_list
from scripts.final_ai_splits import cases_for

PARAGRAPH = re.compile(r"\n[ \t]*\n+")
WORD = re.compile(r"[a-z0-9]{2,}", re.ASCII)


def spans(text: str) -> list[tuple[str, str]]:
    """Retain offsets implicitly: no text is generated for a child span."""
    heading = ""
    children = []
    for raw in PARAGRAPH.split(text):
        part = raw.strip()
        words = part.split()
        if not words:
            continue
        if part.startswith("#") or (
            3 <= len(words) <= 25 and part[0].isupper() and not part.endswith((",", ";"))
            and not re.search(r"[.!?]\s+\S", part)
        ):
            heading = part.lstrip("# ")
        children.append((part, heading))
    return children


def rank_children(query: str, parents: list[dict], *, mode: str) -> list[dict]:
    terms = set((build_or_tsquery(query) or "").split(" | ")) - {""}
    if not parents or not terms:
        return []
    children = []
    for parent in parents:
        units = [(parent["content"], "")] if mode == "whole_chunk" else spans(parent["content"])
        for passage, heading in units:
            tokens = WORD.findall(passage.lower())
            if tokens:
                children.append((parent, Counter(tokens), len(tokens), heading))
    if not children:
        return []
    df = Counter(term for _, counts, _, _ in children for term in terms & counts.keys())
    avg_len = mean(length for _, _, length, _ in children)
    idf = {term: log(1 + (len(children) - freq + 0.5) / (freq + 0.5)) for term, freq in df.items()}
    best: dict[int, dict] = {}
    for parent, counts, length, heading in children:
        norm = 1.2 * (0.25 + 0.75 * length / avg_len)
        score = sum(idf[t] * 2.2 * counts[t] / (counts[t] + norm) for t in sorted(terms & counts.keys()))
        if mode == "heading_metadata" and score:
            metadata = f"{heading} {parent.get('section') or ''} {parent.get('title') or ''}"
            score *= 1 + 0.1 * len(terms.intersection(WORD.findall(metadata.lower())))
        if score > best.get(parent["id"], {}).get("score", 0.0):
            best[parent["id"]] = {**parent, "score": score}
    return sorted(best.values(), key=lambda hit: (-hit["score"], hit["id"]))


def load_parents(conn) -> dict[str, list[dict]]:
    parents: dict[str, list[dict]] = defaultdict(list)
    with conn.cursor() as cur:
        cur.execute("""
            SELECT c.id, c.content, c.chunk_index, c.section, c.content_hash,
                   d.source_id, d.title, d.metadata->>'ticker' AS ticker
            FROM chunks c JOIN documents d ON d.id = c.document_id
            WHERE d.source_type = 'sec_10k' ORDER BY c.id
        """)
        columns = [desc.name for desc in cur.description]
        for row in cur.fetchall():
            hit = dict(zip(columns, row))
            parents[hit["ticker"]].append(hit)
    return parents


def run_retrieval(split: str, *, baseline_only: bool = False) -> dict:
    cases = [c for c in cases_for(split) if c["expected_evidence_ids"]]
    metrics: dict[str, list[dict]] = defaultdict(list)
    with pooled_connection() as conn:
        start = time.perf_counter()
        parents = load_parents(conn) if not baseline_only else {}
        setup_ms = (time.perf_counter() - start) * 1000
        # Warm the incumbent embedding model independently of timed queries.
        from packages.core.embeddings import embed_query

        embed_query("Annual filing and operating expenses")
        for case in cases:
            tickers = case["expected_tickers"]
            ticker = tickers[0] if len(tickers) == 1 else None
            query = case["headline"]
            gold = set(case["expected_evidence_ids"])
            start = time.perf_counter()
            vector = vector_search(query, ticker=ticker, conn=conn)
            lexical = lexical_search(query, ticker=ticker, conn=conn)
            baseline = fuse_rrf(vector, lexical, top_k=20)
            base_s = time.perf_counter() - start
            measured = {"hybrid_rrf_20": (baseline, vector + lexical, base_s)}
            if not baseline_only:
                eligible_parents = (
                    parents[ticker] if ticker else [hit for hits in parents.values() for hit in hits]
                )
                for mode in ("whole_chunk", "paragraph", "heading_metadata"):
                    start = time.perf_counter()
                    candidates = rank_children(query, eligible_parents, mode=mode)[:20]
                    ranked = fuse_rrf(vector, candidates, top_k=20)
                    elapsed = (time.perf_counter() - start) + base_s
                    measured[f"rrf_{mode}"] = (ranked, vector + candidates, elapsed)
                    if mode == "heading_metadata":
                        # Consensus RRF hits score at least 2/(60+20). Keep at
                        # least one result and at most five, without gold labels.
                        selected = [h for h in ranked[:5] if h["rrf_score"] >= 2 / 80]
                        measured["adaptive_heading_metadata"] = (
                            selected or ranked[:1], vector + candidates, elapsed,
                        )
                start = time.perf_counter()
                reranked = rank_children(query, baseline, mode="heading_metadata")
                used = {h["id"] for h in reranked}
                reranked.extend(h for h in baseline if h["id"] not in used)
                measured["parent_pool_child_rerank"] = (
                    reranked, vector + lexical, (time.perf_counter() - start) + base_s,
                )
            for name, (hits, candidates, elapsed) in measured.items():
                labels = [_label(h) for h in hits]
                found = {_label(h) for h in candidates} & gold
                row = _score_list(labels, gold)
                for k in (1, 3, 5, 10):
                    row[f"precision@{k}"] = len(set(labels[:k]) & gold) / k
                    row[f"oracle@{k}"] = min(k, len(gold)) / len(gold)
                    row[f"candidate_oracle@{k}"] = min(k, len(found)) / len(gold)
                context = labels if name.startswith("adaptive") else labels[:3]
                row["context_label_precision"] = len(set(context) & gold) / max(1, len(context))
                row["context_count"] = len(context)
                row["candidate_recall"] = len(found) / len(gold)
                row["latency_upper_bound_ms"] = elapsed * 1000
                metrics[name].append(row)
    return {
        "split": split, "n": len(cases), "parent_load_ms": round(setup_ms, 2),
        "uses_labeled_ticker_for_baseline_comparability": True,
        "results": {
            name: {key: round(mean(row[key] for row in rows), 4) for key in rows[0]}
            for name, rows in metrics.items()
        },
    }


if __name__ == "__main__":
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("development", "calibration"), required=True)
    print(json.dumps(run_retrieval(parser.parse_args().split), indent=2))
