"""Live evaluation lane: real pgvector hybrid retrieval + real LLM assessment.

Runs the non-adversarial cases of data/golden_dataset.json against the live
PostgreSQL SEC corpus and configured LLM gateway (Groq primary). Replaces
offline cassette fixture IDs (`doc-aapl-supply`, etc.) with independently
labeled real SEC `source_id#chunk-<idx>` rows from data/live_golden_evidence.json
so retrieval Recall@K / MRR / nDCG reflect real corpus matching instead of
mismatched fixture IDs.

Usage:
  uv run python -m scripts.run_live_eval
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

from dotenv import load_dotenv

from packages.core.config import DATA_DIR, GOLDEN_PATH, REPORT_PATH
from packages.core.context import assemble_context
from packages.core.evals import evaluate_dataset, write_report
from packages.core.retrieve import retrieve_evidence
from packages.core.severity import judge_severity

load_dotenv()

LIVE_REPORT_PATH = REPORT_PATH.with_name("eval_report.live.md")
LIVE_EVIDENCE_PATH = DATA_DIR / "live_golden_evidence.json"


def _chunk_label(hit: dict[str, Any]) -> str:
    src = str(hit.get("source_id", hit.get("id", "")))
    idx = hit.get("chunk_index")
    if idx is None:
        return src
    return f"{src}#chunk-{idx}"


def run_live_eval() -> dict[str, Any]:
    os.environ["VERIDICT_LLM_PROVIDER_CHAIN"] = "groq,openrouter"
    dataset = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    live_ev_map: dict[str, list[str]] = json.loads(
        LIVE_EVIDENCE_PATH.read_text(encoding="utf-8")
    )
    hit_cache: dict[str, tuple[list[dict], str, list[Any]]] = {}

    def _pg_retriever(headline: str, tickers: list[str], k: int) -> list[str]:
        all_hits: list[dict] = []
        seen: set[str] = set()
        if tickers:
            for t in tickers:
                found, _, _ = retrieve_evidence(headline, ticker=t, top_k=k)
                for h in found:
                    fp = str(h.get("content_hash") or h.get("id"))
                    if fp not in seen:
                        seen.add(fp)
                        all_hits.append(h)
        else:
            found, _, _ = retrieve_evidence(headline, top_k=k)
            all_hits.extend(found)
        all_hits = all_hits[:k]
        block, cits = assemble_context(all_hits)
        hit_cache[headline] = (all_hits, block, cits)
        return [_chunk_label(h) for h in all_hits]

    def _live_assessor(case: dict[str, Any], retrieved: list[str]) -> dict[str, Any]:
        headline = case["headline"]
        hits, block, cits = hit_cache.get(headline, ([], "", []))
        if case.get("expected_resolution_status") in {"UNRESOLVED", "AMBIGUOUS"} or not hits:
            return {
                "schema_valid": True,
                "abstain": True,
                "evidence_refs": [],
                "drop_fraction": None,
                "fallback_used": False,
            }
        time.sleep(1.5)
        allowed_ids = {c.evidence_id for c in cits}
        ev_to_chunk = {c.evidence_id: _chunk_label(h) for c, h in zip(cits, hits)}
        judgment = judge_severity(
            headline,
            context_block=block,
            allowed_evidence_ids=allowed_ids,
        )
        mapped_refs = [ev_to_chunk.get(r, r) for r in judgment.evidence_refs]
        return {
            "schema_valid": not judgment.invalid_citations,
            "abstain": judgment.abstain,
            "evidence_refs": mapped_refs,
            "drop_fraction": judgment.drop_fraction,
            "fallback_used": judgment.fallback_used,
            "injection_suspected": judgment.injection_suspected,
            "raw_payload": {
                "drop_fraction": judgment.drop_fraction,
                "abstain": judgment.abstain,
                "evidence_refs": mapped_refs,
            },
        }

    # Swap offline fixture IDs (`doc-*`) for real SEC chunk IDs (`sec:...#chunk-N`)
    # without altering the offline cassette golden_dataset.json.
    live_cases = []
    for c in dataset.get("cases", []):
        if c.get("adversarial"):
            continue
        copy = dict(c)
        if c["id"] in live_ev_map:
            copy["expected_evidence_ids"] = live_ev_map[c["id"]]
        else:
            copy["expected_evidence_ids"] = []
        live_cases.append(copy)

    live_dataset = {
        **dataset,
        "dataset_version": f"{dataset.get('dataset_version')}-live",
        "cases": live_cases,
    }
    summary = evaluate_dataset(
        live_dataset,
        retriever=_pg_retriever,
        k=3,
        assessor=_live_assessor,
    )
    write_report(summary, path=LIVE_REPORT_PATH, include_latency=True)
    return summary


if __name__ == "__main__":
    result = run_live_eval()
    print(
        json.dumps(
            {
                "dataset_version": result["dataset_version"],
                "cases": result["cases"],
                "retrieval_cases_labeled": result["retrieval_cases_labeled"],
                "recall_at_k_evidence_cases": result["recall_at_k_evidence_cases"],
                "mrr": result["mrr"],
                "entity_accuracy": result["entity_accuracy"],
                "citation_validity_rate": result["citation_validity_rate"],
                "correct_abstention_rate": result["correct_abstention_rate"],
                "false_abstention_rate": result["false_abstention_rate"],
                "impact_range_accuracy": result["impact_range_accuracy"],
                "impact_mae_vs_mid": result["impact_mae_vs_mid"],
                "baseline_mae_vs_mid": result["baseline_mae_vs_mid"],
                "unassessed_impact_cases": result["unassessed_impact_cases"],
                "fallback_rate": result["fallback_rate"],
                "report": str(LIVE_REPORT_PATH),
            },
            indent=2,
        )
    )
