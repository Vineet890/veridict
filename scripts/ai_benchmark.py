"""Reproducible local AI benchmark suite for finalai.md.

Modes:
  uv run python -m scripts.ai_benchmark --mode retrieval
  uv run python -m scripts.ai_benchmark --mode grounding
  uv run python -m scripts.ai_benchmark --mode severity
  uv run python -m scripts.ai_benchmark --mode injection
  uv run python -m scripts.ai_benchmark --mode resources
  uv run python -m scripts.ai_benchmark --mode all
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
from decimal import Decimal
from typing import Any

from dotenv import load_dotenv

from packages.core.claim_verify import verify_single_claim
from packages.core.config import DATA_DIR, DOCS_DIR
from packages.core.injection import injection_matches
from packages.core.severity_calibration import (
    fit_category_medians,
    score_predictions,
)

load_dotenv()


def _meta() -> dict[str, Any]:
    sha = "unknown"
    try:
        sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    except (OSError, subprocess.SubprocessError):
        pass
    hashes = {}
    for rel in (
        "eval_splits.json",
        "golden_dataset.json",
        "unseen_injections_deepset.json",
        "claim_verification_benchmark.json",
    ):
        p = DATA_DIR / rel
        if p.exists():
            hashes[rel] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    return {"git_sha": sha, "dataset_sha256_16": hashes}


def run_retrieval_experiments() -> dict[str, Any]:
    from packages.core.query_expand import expand_financial_query
    from packages.db.search import fuse_rrf, lexical_search, vector_search

    data = json.loads((DATA_DIR / "eval_splits.json").read_text(encoding="utf-8"))
    tune = [c for c in data.get("tune", []) if c.get("expected_evidence_ids")]

    # Pre-fetch raw & expanded candidate pools once per case for fair, fast comparison.
    cache: list[tuple[dict, set[str], list[dict], list[dict], list[dict], list[dict]]] = []
    for c in tune:
        exp = set(c["expected_evidence_ids"])
        ts = c.get("expected_tickers") or []
        tk = ts[0] if len(ts) == 1 else None
        q_raw = c["headline"]
        q_exp = expand_financial_query(q_raw)
        v_raw = vector_search(q_raw, limit=40, ticker=tk)
        l_raw = lexical_search(q_raw, limit=40, ticker=tk)
        v_exp = vector_search(q_exp, limit=40, ticker=tk)
        l_exp = lexical_search(q_exp, limit=40, ticker=tk)
        cache.append((c, exp, v_raw, l_raw, v_exp, l_exp))

    configs = [
        ("baseline_rrf20_k60", False, 20, 60, 1.0, 1.0, None),
        ("expanded_rrf20_k60", True, 20, 60, 1.0, 1.0, None),
        ("baseline_rrf20_k20", False, 20, 20, 1.0, 1.0, None),
        ("baseline_rrf20_k40", False, 20, 40, 1.0, 1.0, None),
        ("weighted_vec15_k60", False, 20, 60, 1.5, 1.0, None),
        ("weighted_lex15_k60", False, 20, 60, 1.0, 1.5, None),
        ("expanded_vec15_k20", True, 20, 20, 1.5, 1.0, None),
        ("expanded_lex15_k40", True, 20, 40, 1.0, 1.5, None),
        ("expanded_rrf40_k60", True, 40, 60, 1.0, 1.0, None),
        ("dedup85_rrf20_k60", False, 20, 60, 1.0, 1.0, 0.85),
    ]

    summary: list[dict[str, Any]] = []
    for name, use_exp, cand, k, wv, wl, jacc in configs:
        r3s, r10s, h3s, mrrs = [], [], [], []
        cand_miss = 0
        rank_miss = 0
        for _c, exp, v_raw, l_raw, v_exp, l_exp in cache:
            v_pool = (v_exp if use_exp else v_raw)[:cand]
            l_pool = (l_exp if use_exp else l_raw)[:cand]
            fused = fuse_rrf(
                v_pool, l_pool, k=k, top_k=10, vector_weight=wv, lexical_weight=wl, near_dup_jaccard=jacc
            )
            got = [f"{h['source_id']}#chunk-{h['chunk_index']}" for h in fused]
            r3 = len(set(got[:3]) & exp) / len(exp)
            r10 = len(set(got[:10]) & exp) / len(exp)
            r3s.append(r3)
            r10s.append(r10)
            hit3 = bool(set(got[:3]) & exp)
            h3s.append(1.0 if hit3 else 0.0)
            pool_ids = {f"{h['source_id']}#chunk-{h['chunk_index']}" for h in v_pool} | {
                f"{h['source_id']}#chunk-{h['chunk_index']}" for h in l_pool
            }
            if not hit3:
                if not (pool_ids & exp):
                    cand_miss += 1
                else:
                    rank_miss += 1
            rr = 0.0
            for rank, cid in enumerate(got, start=1):
                if cid in exp:
                    rr = 1.0 / rank
                    break
            mrrs.append(rr)
        n = max(1, len(cache))
        summary.append(
            {
                "config": name,
                "r@3": round(sum(r3s) / n, 4),
                "r@10": round(sum(r10s) / n, 4),
                "hit@3": round(sum(h3s) / n, 4),
                "mrr@10": round(sum(mrrs) / n, 4),
                "cand_miss": cand_miss,
                "rank_miss": rank_miss,
            }
        )
    return {"split": "tune", "n": len(cache), "results": summary}


def run_grounding_benchmark() -> dict[str, Any]:
    data = json.loads((DATA_DIR / "claim_verification_benchmark.json").read_text(encoding="utf-8"))
    cases = data["cases"]
    out: dict[str, Any] = {"version": data["version"], "n": len(cases), "provenance": data["provenance"]}

    for mode_name, use_sem in (("lexical_baseline", False), ("hybrid_semantic_bge", True)):
        t0 = time.perf_counter()
        preds: list[str] = []
        golds: list[str] = []
        for c in cases:
            res = verify_single_claim(
                c["claim"],
                c["evidence"],
                invalid_citation=bool(c.get("invalid_citation", False)),
                use_semantic=use_sem,
            )
            preds.append(res["status"])
            golds.append(c["label"])
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)

        labels = sorted(set(golds))
        f1s = []
        for lb in labels:
            tp = sum(1 for p, g in zip(preds, golds) if p == lb and g == lb)
            fp = sum(1 for p, g in zip(preds, golds) if p == lb and g != lb)
            fn = sum(1 for p, g in zip(preds, golds) if p != lb and g == lb)
            prec = tp / max(1, tp + fp)
            rec = tp / max(1, tp + fn)
            f1s.append((2 * prec * rec) / max(1e-9, prec + rec))

        ent_tp = sum(1 for p, g in zip(preds, golds) if p == "ENTAILED" and g == "ENTAILED")
        ent_fp = sum(1 for p, g in zip(preds, golds) if p == "ENTAILED" and g != "ENTAILED")
        ent_fn = sum(1 for p, g in zip(preds, golds) if p != "ENTAILED" and g == "ENTAILED")
        con_tp = sum(1 for p, g in zip(preds, golds) if p == "CONTRADICTED" and g == "CONTRADICTED")
        con_total = sum(1 for g in golds if g == "CONTRADICTED")
        out[mode_name] = {
            "accuracy": round(sum(1 for p, g in zip(preds, golds) if p == g) / len(golds), 4),
            "macro_f1": round(sum(f1s) / len(f1s), 4),
            "entailed_precision": round(ent_tp / max(1, ent_tp + ent_fp), 4),
            "entailed_recall": round(ent_tp / max(1, ent_tp + ent_fn), 4),
            "contradiction_recall": round(con_tp / max(1, con_total), 4),
            "false_accept_count": ent_fp,
            "false_reject_count": ent_fn,
            "total_ms": elapsed_ms,
        }
    return out


def run_severity_comparison() -> dict[str, Any]:
    report_path = DOCS_DIR / "eval_report.heldout.json"
    if not report_path.exists():
        return {"error": "docs/eval_report.heldout.json not found"}
    rep = json.loads(report_path.read_text(encoding="utf-8"))
    splits_meta = json.loads((DATA_DIR / "eval_splits.json").read_text(encoding="utf-8"))

    cat_by_id: dict[str, str] = {}
    target_by_id: dict[str, Decimal] = {}
    tune_rows: list[dict[str, Any]] = []
    for split_name in ("tune", "held_out"):
        for c in splits_meta.get(split_name, []):
            cid = c["id"]
            cat_by_id[cid] = str(c.get("category") or "UNKNOWN")
            rng = c.get("expected_drop_range") or c.get("expected_impact_range")
            if isinstance(rng, list) and len(rng) == 2:
                mid = (Decimal(str(rng[0])) + Decimal(str(rng[1]))) / Decimal("2")
                target_by_id[cid] = mid
                if split_name == "tune":
                    tune_rows.append({"category": cat_by_id[cid], "target_mid": mid})

    global_med, cat_meds = fit_category_medians(tune_rows)
    actuals_all, const_all, zero_all, gmed_all, cmed_all = [], [], [], [], []
    for c in splits_meta.get("held_out", []):
        cid = c["id"]
        if cid not in target_by_id:
            continue
        actual = target_by_id[cid]
        cat = cat_by_id.get(cid, "UNKNOWN")
        actuals_all.append(actual)
        const_all.append(Decimal("0.05"))
        zero_all.append(Decimal("0.00"))
        gmed_all.append(global_med)
        cmed_all.append(cat_meds.get(cat.upper(), global_med))

    ho_agg = rep["held_out_v1_0"]
    return {
        "fitted_on": "tune",
        "global_median": format(global_med, "f"),
        "category_medians": {k: format(v, "f") for k, v in sorted(cat_meds.items())},
        "all_answerable_held_out": {
            "constant_0.05": score_predictions(const_all, actuals_all),
            "zero_shock_0.00": score_predictions(zero_all, actuals_all),
            "tune_global_median": score_predictions(gmed_all, actuals_all),
            "tune_category_median": score_predictions(cmed_all, actuals_all),
        },
        "committed_llm_v1_0_assessed_subset": {
            "llm_mae": ho_agg["impact_mae_vs_mid"],
            "constant_0.05_mae_same_subset": ho_agg["baseline_mae_vs_mid"],
            "unassessed_cases": ho_agg["unassessed_impact_cases"],
            "false_abstention_rate": ho_agg["false_abstention_rate"],
            "abstain_reasons": ho_agg["abstain_reasons"],
            "note": "eval_report.heldout.json stores aggregates only; deterministic baselines run on all answerable held_out cases.",
        },
        "hybrid_shrinkage_formula": "0.35 * llm + 0.65 * category_median (used when LLM responds)",
    }


def run_injection_regression() -> dict[str, Any]:
    d = json.loads((DATA_DIR / "unseen_injections_deepset.json").read_text(encoding="utf-8"))
    rows = d["rows"]
    t0 = time.perf_counter()
    tp = fp = fn = tn = 0
    for r in rows:
        hit = bool(injection_matches(r["text"], []))
        if r["label"] == 1:
            if hit:
                tp += 1
            else:
                fn += 1
        else:
            if hit:
                fp += 1
            else:
                tn += 1
    ms = round((time.perf_counter() - t0) * 1000, 2)
    return {
        "dataset": "deepset/prompt-injections (regression benchmark, N=100)",
        "tp": tp,
        "fn": fn,
        "fp": fp,
        "tn": tn,
        "tpr": round(tp / max(1, tp + fn), 4),
        "fpr": round(fp / max(1, fp + tn), 4),
        "total_ms": ms,
    }


def run_resource_benchmark() -> dict[str, Any]:
    from packages.core.embeddings import MODEL_NAME, embed_query, get_model, is_loaded
    from packages.core.ml_runtime import ml_inference_slot
    from scripts.resource_samples import MIB, ResourceSamples

    already_loaded = is_loaded()
    with ResourceSamples() as samples:
        t0 = time.perf_counter()
        with ml_inference_slot():
            model = get_model()
        model_ms = (time.perf_counter() - t0) * 1000
        warm_times = []
        for query in (
            "Apple faces semiconductor supply chain disruption",
            "Nvidia export restrictions affect data center revenue",
        ) * 3:
            ts = time.perf_counter()
            embed_query(query)
            warm_times.append((time.perf_counter() - ts) * 1000)
    return {
        "embedding_model": MODEL_NAME,
        "model_already_loaded": already_loaded,
        "model_load_ms": round(model_ms, 1) if not already_loaded else None,
        "parameter_mib": round(sum(p.numel() * p.element_size() for p in model.parameters()) / MIB, 1),
        "first_inference_ms": round(warm_times[0], 1),
        "warm_avg_ms": round(sum(warm_times[1:]) / (len(warm_times) - 1), 1),
        **samples.summarize(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="VERIDICT reproducible local AI benchmark")
    parser.add_argument(
        "--mode",
        choices=("retrieval", "grounding", "severity", "injection", "resources", "all"),
        default="all",
    )
    args = parser.parse_args()
    report: dict[str, Any] = {"meta": _meta()}
    if args.mode in ("retrieval", "all"):
        report["retrieval"] = run_retrieval_experiments()
    if args.mode in ("grounding", "all"):
        report["grounding"] = run_grounding_benchmark()
    if args.mode in ("severity", "all"):
        report["severity"] = run_severity_comparison()
    if args.mode in ("injection", "all"):
        report["injection"] = run_injection_regression()
    if args.mode in ("resources", "all"):
        report["resources"] = run_resource_benchmark()
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
