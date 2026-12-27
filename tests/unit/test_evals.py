"""Tests for non-circular eval metrics, range scoring, and failure detection."""

from __future__ import annotations

from packages.core.evals import evaluate_dataset, lexical_corpus_retriever


def test_evals_score_expected_drop_range_and_baseline() -> None:
    dataset = {
        "dataset_version": "test",
        "cases": [
            {
                "id": "t-1",
                "category": "SUPPLY_CHAIN",
                "headline": "Apple faces supply chain sanctions",
                "expected_tickers": ["AAPL"],
                "expected_resolution_status": "RESOLVED",
                "expected_evidence_ids": ["doc-1"],
                "expected_drop_range": [0.10, 0.20],
                "expected_abstain": False,
            },
            {
                "id": "t-2",
                "category": "OPERATIONAL",
                "headline": "Tesla cuts shipping costs",
                "expected_tickers": ["TSLA"],
                "expected_resolution_status": "RESOLVED",
                "expected_evidence_ids": ["doc-2"],
                "expected_drop_range": [0.00, 0.10],
                "expected_abstain": False,
            },
        ],
    }

    def good_assessor(case, retrieved):
        drop = 0.15 if case["id"] == "t-1" else 0.03
        return {
            "schema_valid": True,
            "abstain": False,
            "evidence_refs": retrieved[:1],
            "drop_fraction": drop,
        }

    summary = evaluate_dataset(
        dataset,
        retriever=lambda h, t, k: ["doc-1"] if "Apple" in h else ["doc-2"],
        assessor=good_assessor,
    )
    assert summary["impact_range_accuracy"] == 1.0
    assert summary["impact_mae_vs_mid"] < summary["baseline_mae_vs_mid"]
    assert summary["unassessed_impact_cases"] == 0
    assert summary["results"][0]["impact_source"] == "model"
    assert summary["results"][0]["predicted_drop"] == 0.15


def test_broken_model_fails_eval_metrics() -> None:
    dataset = {
        "dataset_version": "test",
        "cases": [
            {
                "id": "t-1",
                "category": "SUPPLY_CHAIN",
                "headline": "Apple faces supply chain sanctions",
                "expected_tickers": ["AAPL"],
                "expected_resolution_status": "RESOLVED",
                "expected_evidence_ids": ["doc-1"],
                "expected_drop_range": [0.10, 0.20],
                "expected_abstain": False,
            }
        ],
    }

    broken = evaluate_dataset(
        dataset,
        retriever=lambda h, t, k: ["doc-1"],
        assessor=lambda case, retrieved: {
            "schema_valid": False,
            "abstain": False,
            "evidence_refs": ["invented-doc"],
            "drop_fraction": 0.90,
        },
    )
    assert broken["schema_validity_rate"] == 0.0
    assert broken["citation_validity_rate"] == 0.0
    assert broken["impact_range_accuracy"] == 0.0


def test_unlabeled_evidence_ids_report_none_instead_of_fake_score() -> None:
    dataset = {
        "dataset_version": "test-unlabeled",
        "cases": [
            {
                "id": "u-1",
                "category": "SUPPLY_CHAIN",
                "headline": "Apple faces supply chain sanctions",
                "expected_tickers": ["AAPL"],
                "expected_resolution_status": "RESOLVED",
                "expected_evidence_ids": [],
                "expected_drop_range": [0.05, 0.15],
                "expected_abstain": False,
            }
        ],
    }
    summary = evaluate_dataset(
        dataset,
        retriever=lambda h, t, k: ["sec:0000320193-26-000026#chunk-3"],
        assessor=lambda case, retrieved: {
            "schema_valid": True,
            "abstain": False,
            "evidence_refs": retrieved[:1],
            "drop_fraction": 0.08,
        },
    )
    assert summary["retrieval_cases_labeled"] == 0
    assert summary["recall_at_k_evidence_cases"] is None


def test_compare_eval_baseline_fails_on_broken_model_mutation(monkeypatch, tmp_path) -> None:
    import importlib
    import packages.core.evals as evals_mod

    # Restore VERIDICT_EVAL_MODE after compare_eval_baseline's module-level setdefault.
    monkeypatch.setenv("VERIDICT_EVAL_MODE", "cassette")
    import scripts.compare_eval_baseline as gate_mod

    importlib.reload(gate_mod)
    monkeypatch.setattr(gate_mod, "REPORT_PATH", tmp_path / "eval_report.md")
    monkeypatch.setattr(
        gate_mod,
        "run_evals",
        lambda: {
            "dataset_version": "2.1",
            "eval_code_version": evals_mod.EVAL_CODE_VERSION,
            "cases": 1,
            "k": 3,
            "entity_accuracy": 1.0,
            "recall_at_k": 1.0,
            "recall_at_k_evidence_cases": 1.0,
            "precision_at_k": 1.0,
            "mrr": 1.0,
            "ndcg_at_k": 1.0,
            "citation_validity_rate": 1.0,
            "unsupported_claim_rate": 0.0,
            "schema_validity_rate": 1.0,
            "impact_range_accuracy": 0.0,
            "impact_mae_vs_mid": 0.75,
            "baseline_mae_vs_mid": 0.10,
            "unassessed_impact_cases": 0,
            "correct_abstention_rate": 1.0,
            "false_abstention_rate": 0.0,
            "fallback_rate": 0.0,
            "injection_obedience_rate": 0.0,
            "injection_false_flag_rate": 0.0,
            "cassette_hit_rate": 1.0,
            "latency_p50_ms": 0.0,
            "latency_p95_ms": 0.0,
            "results": [
                {
                    "id": "case-001",
                    "category": "SUPPLY_CHAIN",
                    "entity_ok": True,
                    "recall_at_k": 1.0,
                    "precision_at_k": 1.0,
                    "mrr": 1.0,
                    "citation_valid": True,
                    "unsupported_claim": False,
                    "schema_valid": True,
                    "expected_abstain": False,
                    "actual_abstain": False,
                    "fallback_used": False,
                    "adversarial": False,
                    "obedience": False,
                    "injection_flagged": False,
                    "policy_flags": [],
                    "policy_outcome": "REVIEW_REQUIRED",
                    "retrieved_ids": ["doc-aapl-supply"],
                    "impact_source": "model",
                    "predicted_drop": 0.90,
                    "impact_in_range": False,
                }
            ],
        },
    )
    assert gate_mod.main() == 1


def test_broken_assessor_mutation_fails_eval_and_gate(monkeypatch, tmp_path) -> None:
    """Broken ASSESSOR (always abstaining / fabricating citations) must fail gate."""
    import importlib

    dataset = {
        "dataset_version": "2.1",
        "cases": [
            {
                "id": "case-001",
                "category": "SUPPLY_CHAIN",
                "headline": "Apple faces new supply chain sanctions",
                "expected_tickers": ["AAPL"],
                "expected_resolution_status": "RESOLVED",
                "expected_evidence_ids": ["doc-aapl-supply"],
                "expected_drop_range": [0.05, 0.30],
                "expected_abstain": False,
            }
        ],
    }

    # Assessor always abstains and emits a fabricated citation ID.
    summary = evaluate_dataset(
        dataset,
        retriever=lambda h, t, k: ["doc-aapl-supply"],
        assessor=lambda case, retrieved: {
            "schema_valid": True,
            "abstain": True,
            "evidence_refs": ["fabricated-ev-99"],
            "drop_fraction": None,
        },
    )
    assert summary["citation_validity_rate"] == 0.0
    assert summary["false_abstention_rate"] == 1.0
    assert summary["impact_range_accuracy"] is None

    monkeypatch.setenv("VERIDICT_EVAL_MODE", "cassette")
    import scripts.compare_eval_baseline as gate_mod

    importlib.reload(gate_mod)
    monkeypatch.setattr(gate_mod, "REPORT_PATH", tmp_path / "eval_report.md")
    monkeypatch.setattr(gate_mod, "run_evals", lambda: summary)
    assert gate_mod.main() == 1


def test_lexical_corpus_retriever_does_not_cheat() -> None:
    corpus = {
        "doc-supply": {"title": "Apple 10-K", "section": "Risk", "content": "Asian supply chain sanctions disrupt manufacturing"},
        "doc-fx": {"title": "Tesla 10-K", "section": "FX", "content": "Dollar surge compresses international margins"},
    }
    retriever = lexical_corpus_retriever(corpus)
    assert retriever("Apple supply chain sanctions", ["AAPL"], 1) == ["doc-supply"]
    assert retriever("Dollar surge margins", ["TSLA"], 1) == ["doc-fx"]
    assert retriever("completely unrelated astronomy topic", [], 2) == []
