"""Unit tests for finalai.md AI optimization modules."""

from __future__ import annotations

from decimal import Decimal

import httpx
import pytest

from packages.core.abstention import classify_eligibility
from packages.core.claim_verify import verify_assessment_claims, verify_single_claim
from packages.core.llm import LLMError, _provider_config, _ProviderSkipped
from packages.core.net_security import UnsafeURLError, loopback_origin, post_loopback_chat_json
from packages.core.query_expand import expand_financial_query, matched_expansion_groups
from packages.core.severity_calibration import (
    fit_category_medians,
    hybrid_shrinkage_estimate,
    score_predictions,
)
from packages.db.search import fuse_rrf


def test_query_expansion_is_grounded_and_deterministic() -> None:
    q = "Nvidia reports cybersecurity breach impacting cloud systems"
    expanded = expand_financial_query(q)
    assert expanded.startswith(q)
    assert "information" in expanded
    assert "cyber" in matched_expansion_groups(q)
    # Unrelated financial headline stays untouched.
    plain = "Quarterly board dividend meeting scheduled"
    assert expand_financial_query(plain) == plain
    assert matched_expansion_groups(plain) == []


def test_weighted_rrf_and_near_duplicate_suppression() -> None:
    v_hits = [
        {"id": 1, "content_hash": "h1", "content": "apple supply chain risk asia manufacturing"},
        {"id": 2, "content_hash": "h2", "content": "apple supply chain risk asia manufacturing"},
        {"id": 3, "content_hash": "h3", "content": "nvidia export control chip gpu revenue"},
    ]
    l_hits = [
        {"id": 3, "content_hash": "h3", "content": "nvidia export control chip gpu revenue"},
    ]
    fused = fuse_rrf(v_hits, l_hits, k=20, top_k=3, vector_weight=1.0, lexical_weight=1.5, near_dup_jaccard=0.85)
    ids = [h["id"] for h in fused]
    assert ids[0] == 3
    assert 2 not in ids  # near-duplicate of id=1 suppressed


def test_claim_verifier_catches_all_deterministic_contradictions() -> None:
    # Invalid citation.
    assert verify_single_claim("Apple faces risk.", [], invalid_citation=True, use_semantic=False)["status"] == "INVALID_CITATION"
    # Insufficient evidence.
    assert verify_single_claim("Apple faces risk.", [], use_semantic=False)["status"] == "INSUFFICIENT_EVIDENCE"
    # Negation polarity flip.
    neg = verify_single_claim(
        "Apple experienced no material impact from supplier disruptions.",
        ["Apple experienced material adverse impact from severe supplier disruptions."],
        use_semantic=False,
    )
    assert neg["status"] == "CONTRADICTED"
    # Percentage mismatch.
    pct = verify_single_claim(
        "Microsoft international sales fell 25% due to FX.",
        ["Microsoft reported international sales rose 4% on constant currency."],
        use_semantic=False,
    )
    assert pct["status"] == "CONTRADICTED"
    # Year mismatch.
    yr = verify_single_claim(
        "Tesla recall notice was filed in 2022.",
        ["Tesla recall notice was submitted to regulators in 2025."],
        use_semantic=False,
    )
    assert yr["status"] == "CONTRADICTED"
    # Currency mismatch.
    ccy = verify_single_claim(
        "JPMorgan regulatory fines denominated in EUR.",
        ["JPMorgan regulatory penalties denominated in USD."],
        use_semantic=False,
    )
    assert ccy["status"] == "CONTRADICTED"
    # Issuer mismatch.
    iss = verify_single_claim(
        "Tesla faces export bans on GPU accelerators.",
        ["Nvidia faces export bans on GPU accelerators."],
        use_semantic=False,
    )
    assert iss["status"] == "CONTRADICTED"

    # Multi-sentence rationale with one contradiction escalates overall_status.
    agg = verify_assessment_claims(
        "Nvidia faces export limits. Tesla faces export bans on GPU accelerators.",
        ["ev_01"],
        {"ev_01": "Nvidia faces export bans on GPU accelerators."},
        use_semantic=False,
    )
    assert agg["overall_status"] == "CONTRADICTED"


def test_claim_verifier_reports_unavailable_when_embedder_fails() -> None:
    def _boom(_text: str) -> list[float]:
        raise RuntimeError("model unavailable")

    res = verify_single_claim(
        "Apple faces supply chain risk.",
        ["Apple relies on third-party manufacturing partners."],
        use_semantic=True,
        embed_fn=_boom,
    )
    assert res["status"] == "VERIFICATION_UNAVAILABLE"


def test_abstention_eligibility_taxonomy() -> None:
    assert classify_eligibility(resolution_status="RESOLVED", evidence_count=2, injection_suspected=True) == "security_review"
    assert classify_eligibility(resolution_status="UNRESOLVED", evidence_count=0) == "unsupported_issuer"
    assert classify_eligibility(resolution_status="RESOLVED", evidence_count=0) == "insufficient_evidence"
    assert classify_eligibility(resolution_status="RESOLVED", evidence_count=2, claim_status="CONTRADICTED") == "conflicting_evidence"
    assert classify_eligibility(resolution_status="RESOLVED", evidence_count=2, fallback_reason="429 rate limit") == "rate_limited"
    assert classify_eligibility(resolution_status="RESOLVED", evidence_count=2, fallback_reason="schema error") == "invalid_structured_output"
    assert classify_eligibility(resolution_status="RESOLVED", evidence_count=2, claim_status="VERIFICATION_UNAVAILABLE") == "verification_unavailable"
    assert classify_eligibility(resolution_status="RESOLVED", evidence_count=2, model_abstained=True) == "model_abstain"
    assert classify_eligibility(resolution_status="RESOLVED", evidence_count=2) == "valid_assessment"


def test_severity_calibration_and_scoring() -> None:
    tune = [
        {"category": "SUPPLY_CHAIN", "target_mid": "0.04"},
        {"category": "SUPPLY_CHAIN", "target_mid": "0.06"},
        {"category": "CYBER_INCIDENT", "target_mid": "0.03"},
    ]
    gmed, cmeds = fit_category_medians(tune)
    assert gmed == Decimal("0.0400")
    assert cmeds["SUPPLY_CHAIN"] == Decimal("0.0500")
    est = hybrid_shrinkage_estimate(
        llm_fraction=Decimal("0.02"),
        category="SUPPLY_CHAIN",
        global_median=gmed,
        category_medians=cmeds,
        llm_weight=Decimal("0.50"),
    )
    assert est == Decimal("0.0350")
    sc = score_predictions([Decimal("0.04"), Decimal("0.06")], [Decimal("0.05"), Decimal("0.05")])
    assert sc["mae"] == "0.0100"
    assert sc["median_ae"] == "0.0100"


def test_ollama_provider_loopback_only_and_skips_when_unconfigured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VERIDICT_LOCAL_LLM_URL", raising=False)
    with pytest.raises(_ProviderSkipped):
        _provider_config("ollama")

    monkeypatch.setenv("VERIDICT_LOCAL_LLM_URL", "http://example.com:11434")
    with pytest.raises(LLMError, match="loopback"):
        _provider_config("ollama")

    monkeypatch.setenv("VERIDICT_LOCAL_LLM_URL", "http://127.0.0.1:11434")
    url, _key, hosts = _provider_config("ollama")
    assert url == "http://127.0.0.1:11434/v1/chat/completions"
    assert hosts == frozenset({"127.0.0.1"})


@pytest.mark.parametrize("origin", [
    "http://127.0.0.1.example.com:11434", "http://127.0.0.1@status.example",
    "http://localhost:11434/api", "http://localhost:11434?redirect=true",
])
def test_local_inference_rejects_origins_outside_the_fixed_chat_boundary(origin: str) -> None:
    with pytest.raises(UnsafeURLError):
        loopback_origin(origin)


def test_local_inference_uses_literal_loopback_and_refuses_redirects() -> None:
    requests = []

    def redirect(request: httpx.Request) -> httpx.Response:
        requests.append(str(request.url))
        return httpx.Response(307, headers={"Location": "http://127.0.0.1:11434/other"})

    with pytest.raises(UnsafeURLError, match="redirect"):
        post_loopback_chat_json(
            "http://localhost:11434", payload_bytes=b"{}", headers={},
            timeout_seconds=1, max_bytes=1024, transport=httpx.MockTransport(redirect),
        )
    assert requests == ["http://127.0.0.1:11434/v1/chat/completions"]
