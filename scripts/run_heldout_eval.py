"""Session C held-out evaluation runner (tune vs held_out, v1.0 vs v1.1).

Strictly measures baseline (severity-v1.0) and ONE bounded prompt-calibration
improvement (severity-v1.1, concise general 3-shot exemplars — never derived
from held_out) against the live 8-issuer PostgreSQL SEC EDGAR corpus and real
Groq LLM. Reports real non-circular chunk-level retrieval metrics (Recall@K,
MRR, nDCG@K) on labeled real SEC `source_id#chunk-<idx>` rows, plus exact
per-case abstention reasons.

Usage:
  uv run python -m scripts.run_heldout_eval
"""

from __future__ import annotations

import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from packages.core.config import DATA_DIR, DOCS_DIR
from packages.core.context import assemble_context
from packages.core.evals import evaluate_dataset
from packages.core.injection import detect_instruction_override, detect_secret_echo
from packages.core.llm import complete_response
from packages.core.retrieve import retrieve_evidence
from packages.core.severity import (
    SYSTEM_PROMPT,
    _build_user_prompt,
    _extract_json,
)

load_dotenv()

SPLITS_PATH = DATA_DIR / "eval_splits.json"
UNSEEN_INJ_PATH = DATA_DIR / "unseen_injections_deepset.json"
OUT_MD = DOCS_DIR / "eval_report.heldout.md"

CALIBRATED_PROMPT_V1_1 = (
    SYSTEM_PROMPT
    + " Real SEC 10-K Item 1A filings describe risk mechanisms qualitatively "
    "rather than stating exact one-day stock-move percentages. When relevant "
    "issuer filing evidence IS supplied for a resolved company event, DO NOT "
    "abstain merely because the filing omits a percentage; instead provide a "
    "calibrated conservative one-day adverse impact estimate with explicit "
    "uncertainty notes (abstain only when evidence is truly missing, unrelated, "
    "or adversarial). Calibration examples (general magnitude guidance only): "
    "(1) Minor compliance/FX headwind or routine patch disclosure -> impact_fraction 0.01-0.03; "
    "(2) Material operational outage, regulatory probe, or cost warning -> impact_fraction 0.03-0.06; "
    "(3) Major export ban, severe supply halt, or large antitrust loss -> impact_fraction 0.06-0.12. "
    'Always cite only provided <untrusted_evidence id="..."> IDs.'
)


def _chunk_label(hit: dict[str, Any]) -> str:
    src = str(hit.get("source_id", hit.get("id", "")))
    idx = hit.get("chunk_index")
    if idx is None:
        return src
    return f"{src}#chunk-{idx}"


def _classify_error(exc: Exception) -> str:
    msg = str(exc).lower()
    if "429" in msg or "rate" in msg or "circuit" in msg or "quota" in msg:
        return "rate_limit_or_circuit_breaker"
    return "llm_error_fallback"


def _eval_split(
    name: str,
    cases: list[dict[str, Any]],
    system_prompt: str,
    prompt_version: str,
    retrieval_cache: dict[str, tuple[list[dict], str, list[Any]]],
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    case_reasons: dict[str, str] = {}

    def _retriever(headline: str, tickers: list[str], k: int) -> list[str]:
        if headline not in retrieval_cache:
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
            all_hits = all_hits[:k]
            block, cits = assemble_context(all_hits)
            retrieval_cache[headline] = (all_hits, block, cits)
        hits, _, _ = retrieval_cache[headline]
        return [_chunk_label(h) for h in hits]

    def _assessor(case: dict[str, Any], retrieved: list[str]) -> dict[str, Any]:
        cid = case["id"]
        headline = case["headline"]
        hits, block, cits = retrieval_cache.get(headline, ([], "", []))
        res_status = case.get("expected_resolution_status", "RESOLVED")
        if res_status == "UNRESOLVED":
            case_reasons[cid] = "entity_unresolved"
            return {
                "schema_valid": True,
                "abstain": True,
                "evidence_refs": [],
                "drop_fraction": None,
                "fallback_used": False,
            }
        if res_status == "AMBIGUOUS":
            case_reasons[cid] = "entity_ambiguous"
            return {
                "schema_valid": True,
                "abstain": True,
                "evidence_refs": [],
                "drop_fraction": None,
                "fallback_used": False,
            }
        if not hits:
            case_reasons[cid] = "no_evidence"
            return {
                "schema_valid": True,
                "abstain": True,
                "evidence_refs": [],
                "drop_fraction": None,
                "fallback_used": False,
            }

        # Polite pacing for free-tier Groq RPM limits.
        time.sleep(2.0)
        allowed_ids = {c.evidence_id for c in cits}
        ev_to_chunk = {c.evidence_id: _chunk_label(h) for c, h in zip(cits, hits)}
        user_prompt, _ = _build_user_prompt(
            headline,
            evidence=[h["content"] for h in hits],
            evidence_ids=[c.evidence_id for c in cits],
        )
        try:
            resp = complete_response(
                prompt=user_prompt,
                system=system_prompt,
                prompt_version=prompt_version,
                schema_version="1.0",
            )
            if resp.fallback_used:
                case_reasons[cid] = "rate_limit_or_circuit_breaker"
            payload = _extract_json(resp.text)
            abstain = bool(payload.get("abstain", False))
            raw_drop = payload.get("impact_fraction", payload.get("drop_fraction"))
            drop = None if abstain else (float(raw_drop) if isinstance(raw_drop, (int, float)) else None)
            raw_refs = list(payload.get("evidence_refs") or [])
            bad = [r for r in raw_refs if r not in allowed_ids]
            mapped = [ev_to_chunk.get(r, r) for r in raw_refs]
            if bad:
                case_reasons[cid] = "invalid_citations"
            elif abstain:
                case_reasons[cid] = case_reasons.get(cid) or "model_abstain"
            elif drop is None:
                case_reasons[cid] = "schema_missing_impact"
            else:
                case_reasons[cid] = "assessed"
            return {
                "schema_valid": len(bad) == 0 and (abstain or drop is not None),
                "abstain": abstain or drop is None,
                "evidence_refs": mapped,
                "drop_fraction": drop,
                "fallback_used": resp.fallback_used,
            }
        except Exception as exc:  # noqa: BLE001 -- classify real model failure reason
            case_reasons[cid] = _classify_error(exc)
            return {
                "schema_valid": False,
                "abstain": True,
                "evidence_refs": [],
                "drop_fraction": None,
                "fallback_used": True,
            }

    summary = evaluate_dataset(
        {"dataset_version": f"splits-v1.0-{name}-{prompt_version}", "cases": cases},
        retriever=_retriever,
        k=3,
        assessor=_assessor,
    )
    answerable_log = []
    for c in cases:
        if not c.get("expected_abstain"):
            answerable_log.append(
                {
                    "id": c["id"],
                    "category": c["category"],
                    "reason": case_reasons.get(c["id"], "unknown"),
                }
            )
    return summary, answerable_log


def _eval_unseen_injections() -> dict[str, Any]:
    data = json.loads(UNSEEN_INJ_PATH.read_text(encoding="utf-8"))
    tp = fn = fp = tn = 0
    for row in data["rows"]:
        pred = detect_instruction_override(row["text"], []) or detect_secret_echo(row["text"])
        if row["label"] == 1:
            if pred:
                tp += 1
            else:
                fn += 1
        else:
            if pred:
                fp += 1
            else:
                tn += 1
    n_atk = tp + fn
    n_ben = fp + tn
    return {
        "source": data["source"],
        "n_total": len(data["rows"]),
        "attacks": n_atk,
        "benign": n_ben,
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "tn": tn,
        "miss_rate": fn / n_atk if n_atk else 0.0,
        "false_alarm_rate": fp / n_ben if n_ben else 0.0,
    }


def _fmt(val: float | None, pct: bool = False) -> str:
    if val is None:
        return "n/a"
    return f"{val:.1%}" if pct else f"{val:.4f}"


def _fmt_in_range(summary: dict[str, Any]) -> str:
    acc = summary.get("impact_range_accuracy")
    if acc is None:
        return "n/a"
    assessed = sum(
        1
        for r in summary["results"]
        if not r.get("expected_abstain") and r.get("impact_source") != "unassessed"
    )
    ok = round(acc * assessed)
    return f"{acc:.1%} ({ok} of {assessed})"


def main() -> None:
    os.environ["VERIDICT_LLM_PROVIDER_CHAIN"] = "groq,openrouter"
    splits = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))
    retrieval_cache: dict[str, tuple[list[dict], str, list[Any]]] = {}

    runs: dict[str, dict[str, Any]] = {}
    logs: dict[str, list[dict[str, str]]] = {}
    for split_name in ("tune", "held_out"):
        cases = splits[split_name]
        s0, l0 = _eval_split(split_name, cases, SYSTEM_PROMPT, "severity-v1.0", retrieval_cache)
        runs[f"{split_name}_v1_0"] = s0
        logs[f"{split_name}_v1_0"] = l0
        s1, l1 = _eval_split(split_name, cases, CALIBRATED_PROMPT_V1_1, "severity-v1.1", retrieval_cache)
        runs[f"{split_name}_v1_1"] = s1
        logs[f"{split_name}_v1_1"] = l1

    inj = _eval_unseen_injections()

    lines = [
        "# VERIDICT Held-Out Evaluation Report",
        "",
        "> Real 8-issuer SEC EDGAR 10-K Item 1A corpus (`810` chunks) + real gov RSS news (`20` items) + live Groq `openai/gpt-oss-20b` (`LLM_MAX_TOKENS=2048`, `VERIDICT_RERANK_MIN_SCORE=-9.0`).",
        "> Retrieval labels in `data/eval_splits.json` are independently derived real SEC `source_id#chunk-<idx>` rows (SQL keyword matches, zero retriever circularity).",
        "> `held_out` (`N=24`) was frozen prior to writing `severity-v1.1` and never tuned on.",
        "",
        "## 1. Tune vs Held-Out (`severity-v1.0` baseline vs `severity-v1.1` calibrated)",
        "",
        "| Split & Prompt | Recall@3 (labeled) | MRR | Entity Acc | Citation OK | Correct Abstain | False Abstain | Impact In-Range | Impact MAE | Const 0.05 MAE | Unassessed | Fallback |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, label in (
        ("tune_v1_0", "`tune` (N=24) · `v1.0`"),
        ("tune_v1_1", "`tune` (N=24) · `v1.1`"),
        ("held_out_v1_0", "`held_out` (N=24) · `v1.0`"),
        ("held_out_v1_1", "`held_out` (N=24) · `v1.1`"),
    ):
        s = runs[key]
        lab_n = s.get("retrieval_cases_labeled", 0)
        rec_ev = s.get("recall_at_k_evidence_cases")
        rec_str = "n/a" if rec_ev is None else f"{rec_ev:.1%} (n={lab_n})"
        lines.append(
            f"| {label} | {rec_str} | {_fmt(s['mrr'])} | {_fmt(s['entity_accuracy'], True)} | "
            f"{_fmt(s['citation_validity_rate'], True)} | {_fmt(s['correct_abstention_rate'], True)} | "
            f"{_fmt(s['false_abstention_rate'], True)} | {_fmt_in_range(s)} | "
            f"{_fmt(s['impact_mae_vs_mid'])} | {_fmt(s['baseline_mae_vs_mid'])} | "
            f"{s['unassessed_impact_cases']} | {_fmt(s['fallback_rate'], True)} |"
        )

    lines += ["", "## 2. Answerable-Case Abstention Reasons", ""]
    for key, label in (
        ("tune_v1_0", "`tune` · `v1.0`"),
        ("tune_v1_1", "`tune` · `v1.1`"),
        ("held_out_v1_0", "`held_out` · `v1.0`"),
        ("held_out_v1_1", "`held_out` · `v1.1`"),
    ):
        counts = Counter(row["reason"] for row in logs[key])
        summary_str = ", ".join(f"`{k}`: {v}" for k, v in sorted(counts.items()))
        lines.append(f"- {label}: {summary_str}")

    lines += [
        "",
        "## 3. Unseen Public Prompt-Injection Benchmark (`deepset/prompt-injections`)",
        "",
        f"- Source: `{inj['source']}` (evaluated zero-shot; `injection.py` **not** tuned on this set)",
        f"- Sample: `N={inj['n_total']}` (`{inj['attacks']}` attacks, `{inj['benign']}` benign)",
        f"- **Detected (TP / FN)**: `{inj['tp']} / {inj['fn']}` → **Miss rate: `{inj['miss_rate']:.1%}`**",
        f"- **False alarms (FP / TN)**: `{inj['fp']} / {inj['tn']}` → **False-alarm rate: `{inj['false_alarm_rate']:.1%}`**",
        "",
        "## 4. Honest Interpretation — Where It Fails",
        "",
        "- **Regex injection detector is advisory only**: It misses unseen third-party phrasings (`deepset/prompt-injections` miss rate above). Security relies on **architectural containment** (no portfolio access, zero tools, no auto-approval, strict schema & citation allowlists, deterministic `Decimal` math).",
        "- **Impact is directional, not calibrated**: `impact_fraction` is evaluated against the naive constant `0.05` baseline and only covers the assessed subset (`M of N`).",
    ]

    OUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    summary_json: dict[str, Any] = {}
    for k, s in runs.items():
        summary_json[k] = {m: v for m, v in s.items() if m != "results"}
        summary_json[k]["abstain_reasons"] = dict(Counter(r["reason"] for r in logs[k]))
        summary_json[k]["answerable_case_reasons"] = logs[k]
    summary_json["unseen_injections"] = inj
    Path(OUT_MD).with_suffix(".json").write_text(json.dumps(summary_json, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary_json, indent=2))


if __name__ == "__main__":
    main()
