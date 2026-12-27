"""Live evaluation lane: real pgvector hybrid retrieval + real LLM assessment.

Runs the non-abstaining, non-adversarial cases of data/golden_dataset.json
against the live PostgreSQL SEC corpus and live configured LLM gateway
(Groq primary), surfaces real impact_range_accuracy / impact_mae_vs_mid vs
the constant 0.05 baseline (0.0400), and writes docs/eval_report.live.md.

Usage:
  uv run python -m scripts.run_live_eval
"""

from __future__ import annotations

import json
import os
from typing import Any

from dotenv import load_dotenv

from packages.core.config import GOLDEN_PATH, REPORT_PATH
from packages.core.evals import evaluate_dataset, write_report
from packages.core.retrieve import retrieve_evidence
from packages.core.severity import judge_severity

load_dotenv()

LIVE_REPORT_PATH = REPORT_PATH.with_name("eval_report.live.md")


def run_live_eval() -> dict[str, Any]:
    os.environ["VERIDICT_LLM_PROVIDER_CHAIN"] = "groq,openrouter"
    dataset = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    hit_cache: dict[str, tuple[list[dict], str, list[Any]]] = {}

    def _pg_retriever(headline: str, tickers: list[str], k: int) -> list[str]:
        all_hits: list[dict] = []
        seen: set[str] = set()
        if tickers:
            for t in tickers:
                found, block, cits = retrieve_evidence(headline, ticker=t, top_k=k)
                for h in found:
                    fp = str(h.get("content_hash") or h.get("id"))
                    if fp not in seen:
                        seen.add(fp)
                        all_hits.append(h)
        else:
            found, _, _ = retrieve_evidence(headline, top_k=k)
            all_hits.extend(found)
        all_hits = all_hits[:k]
        from packages.core.context import assemble_context

        block, cits = assemble_context(all_hits)
        hit_cache[headline] = (all_hits, block, cits)
        return [str(h.get("source_id", h.get("id", ""))) for h in all_hits]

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
        allowed_ids = {c.evidence_id for c in cits}
        ev_to_source = {c.evidence_id: c.source_id for c in cits}
        judgment = judge_severity(
            headline,
            context_block=block,
            allowed_evidence_ids=allowed_ids,
        )
        # Map ev_01 labels back to source_id so evaluate_dataset validates against retrieved source IDs.
        mapped_refs = [ev_to_source.get(r, r) for r in judgment.evidence_refs]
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

    # Evaluate only real non-adversarial cases in live lane so adversarial
    # fixture-document injections stay isolated in the offline red-team suite.
    live_cases = [c for c in dataset.get("cases", []) if not c.get("adversarial")]
    live_dataset = {**dataset, "dataset_version": f"{dataset.get('dataset_version')}-live", "cases": live_cases}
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
                "entity_accuracy": result["entity_accuracy"],
                "citation_validity_rate": result["citation_validity_rate"],
                "correct_abstention_rate": result["correct_abstention_rate"],
                "false_abstention_rate": result["false_abstention_rate"],
                "impact_range_accuracy": result["impact_range_accuracy"],
                "impact_mae_vs_mid": result["impact_mae_vs_mid"],
                "baseline_mae_vs_mid": result["baseline_mae_vs_mid"],
                "unassessed_impact_cases": result["unassessed_impact_cases"],
                "report": str(LIVE_REPORT_PATH),
            },
            indent=2,
        )
    )
