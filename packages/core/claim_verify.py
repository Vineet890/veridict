"""Hybrid semantic + deterministic claim verification (finalai.md §5).

Supplements citation-ID allowlists and the lexical-overlap baseline with:
1. Deterministic hard-consistency checks:
   - Invalid citation IDs (`INVALID_CITATION`).
   - Numeric / percentage contradictions (`CONTRADICTED`).
   - Year/date contradictions (`CONTRADICTED`).
   - Polarity / negation contradictions (`CONTRADICTED`).
   - Currency / issuer mismatches (`CONTRADICTED`).
2. Semantic sentence similarity using the ALREADY-CACHED CPU-fast embedding
   model (`BAAI/bge-small-en-v1.5`, zero extra downloads) — explicitly labeled
   `semantic_embedding_cosine` (NOT falsely claimed as a DeBERTa NLI model).

Returns explicit status per claim:
  ENTAILED | CONTRADICTED | NEUTRAL | INSUFFICIENT_EVIDENCE |
  INVALID_CITATION | VERIFICATION_UNAVAILABLE
"""

from __future__ import annotations

import math
import re
from typing import Any, Literal

from packages.core.context import verify_claim_grounding

ClaimStatus = Literal[
    "ENTAILED",
    "CONTRADICTED",
    "NEUTRAL",
    "INSUFFICIENT_EVIDENCE",
    "INVALID_CITATION",
    "VERIFICATION_UNAVAILABLE",
]

VERIFIER_VERSION = "claim-verify-hybrid-v1.0"

_NEGATION_RE = re.compile(
    r"\b(?:no|not|never|none|neither|without|failed\s+to|immaterial|unaffected|absent|free\s+of)\b",
    re.IGNORECASE,
)
_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_YEAR_RE = re.compile(r"\b(20[1-3]\d)\b")
_CCY_RE = re.compile(r"\b(USD|EUR|GBP|JPY|CNY|INR)\b")
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")

_KNOWN_TICKER_NAMES = {
    "AAPL": ("apple", "aapl"),
    "MSFT": ("microsoft", "msft"),
    "NVDA": ("nvidia", "nvda"),
    "TSLA": ("tesla", "tsla"),
    "AMZN": ("amazon", "amzn"),
    "GOOGL": ("google", "alphabet", "googl"),
    "META": ("meta", "facebook"),
    "JPM": ("jpmorgan", "jp morgan", "jpm"),
}


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def _split_claims(text: str) -> list[str]:
    parts = [p.strip() for p in _SENT_SPLIT_RE.split(text.strip()) if len(p.strip()) >= 8]
    return parts[:12]


def _check_deterministic_contradictions(
    claim: str,
    evidence_text: str,
) -> list[str]:
    reasons: list[str] = []
    ev_low = evidence_text.lower()
    cl_low = claim.lower()

    # 1. Currency contradiction: explicit currency code absent from evidence that specifies another.
    cl_ccy = set(_CCY_RE.findall(claim.upper()))
    ev_ccy = set(_CCY_RE.findall(evidence_text.upper()))
    if cl_ccy and ev_ccy and not (cl_ccy & ev_ccy):
        reasons.append(f"currency_mismatch:{sorted(cl_ccy)} vs {sorted(ev_ccy)}")

    # 2. Year/date contradiction: claim asserts a year absent from evidence that names a different year.
    cl_years = set(_YEAR_RE.findall(claim))
    ev_years = set(_YEAR_RE.findall(evidence_text))
    if cl_years and ev_years and not (cl_years & ev_years):
        reasons.append(f"year_mismatch:{sorted(cl_years)} vs {sorted(ev_years)}")

    # 3. Percentage contradiction: claim states a percentage absent from evidence that states percentages.
    cl_pcts = set(_PCT_RE.findall(claim))
    ev_pcts = set(_PCT_RE.findall(evidence_text))
    if cl_pcts and ev_pcts:
        cl_vals = {float(x) for x in cl_pcts}
        ev_vals = {float(x) for x in ev_pcts}
        # Contradiction only when no claim percentage is within 0.5pp of any evidence percentage.
        if all(all(abs(cv - ev) > 0.5 for ev in ev_vals) for cv in cl_vals):
            reasons.append(f"percent_mismatch:{sorted(cl_pcts)} vs {sorted(ev_pcts)}")

    # 4. Issuer contradiction: claim names a tracked company absent from evidence that names another.
    cl_issuers = {t for t, aliases in _KNOWN_TICKER_NAMES.items() if any(re.search(rf"\b{re.escape(a)}\b", cl_low) for a in aliases)}
    ev_issuers = {t for t, aliases in _KNOWN_TICKER_NAMES.items() if any(re.search(rf"\b{re.escape(a)}\b", ev_low) for a in aliases)}
    if cl_issuers and ev_issuers and not (cl_issuers & ev_issuers):
        reasons.append(f"issuer_mismatch:{sorted(cl_issuers)} vs {sorted(ev_issuers)}")

    # 5. Direct negation polarity flip on shared key risk clauses (requires high lexical overlap).
    lex = verify_claim_grounding(claim, [evidence_text], min_overlap=0.35)
    if lex["overlap_ratio"] >= 0.45:  # type: ignore[operator]
        cl_neg = bool(_NEGATION_RE.search(cl_low))
        ev_neg = bool(_NEGATION_RE.search(ev_low))
        if cl_neg != ev_neg:
            reasons.append("negation_polarity_flip")

    return reasons


def verify_single_claim(
    claim: str,
    cited_evidence_texts: list[str],
    *,
    invalid_citation: bool = False,
    use_semantic: bool = True,
    entail_cosine: float = 0.62,
    neutral_cosine: float = 0.40,
    embed_fn: Any | None = None,
) -> dict[str, Any]:
    """Verify one atomic claim against its cited evidence passages."""
    if invalid_citation:
        return {
            "claim": claim,
            "status": "INVALID_CITATION",
            "method": VERIFIER_VERSION,
            "reasons": ["cited_evidence_id_not_in_context"],
            "score": 0.0,
        }
    if not cited_evidence_texts:
        return {
            "claim": claim,
            "status": "INSUFFICIENT_EVIDENCE",
            "method": VERIFIER_VERSION,
            "reasons": ["no_cited_evidence_passages"],
            "score": 0.0,
        }

    joined = " ".join(cited_evidence_texts)
    contradictions = _check_deterministic_contradictions(claim, joined)
    if contradictions:
        return {
            "claim": claim,
            "status": "CONTRADICTED",
            "method": VERIFIER_VERSION,
            "reasons": contradictions,
            "score": 0.0,
        }

    lex = verify_claim_grounding(claim, cited_evidence_texts, min_overlap=0.25)
    lex_ratio = float(lex["overlap_ratio"])  # type: ignore[arg-type]

    if not use_semantic:
        status: ClaimStatus = "ENTAILED" if lex_ratio >= 0.35 else "NEUTRAL"
        return {
            "claim": claim,
            "status": status,
            "method": "lexical_baseline",
            "reasons": [] if status == "ENTAILED" else ["low_lexical_overlap"],
            "score": round(lex_ratio, 4),
        }

    try:
        if embed_fn is None:
            from packages.core.embeddings import embed_query as _default_embed

            embed_fn = _default_embed
        c_vec = embed_fn(claim)
        best_sim = 0.0
        for ev_text in cited_evidence_texts:
            # Check both full passage and individual sentences for sharper grounding.
            candidates = [ev_text[:800]] + [s for s in _SENT_SPLIT_RE.split(ev_text) if len(s) >= 20][:12]
            for cand in candidates:
                sim = _cosine(c_vec, embed_fn(cand))
                if sim > best_sim:
                    best_sim = sim
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        return {
            "claim": claim,
            "status": "VERIFICATION_UNAVAILABLE",
            "method": "semantic_embedding_cosine",
            "reasons": [type(exc).__name__],
            "score": round(lex_ratio, 4),
        }

    if best_sim >= entail_cosine and lex_ratio >= 0.15:
        status = "ENTAILED"
        reasons = ["semantic_and_lexical_support"]
    elif best_sim >= neutral_cosine:
        status = "NEUTRAL"
        reasons = ["insufficient_semantic_entailment"]
    else:
        status = "NEUTRAL"
        reasons = ["low_semantic_similarity"]

    return {
        "claim": claim,
        "status": status,
        "method": "semantic_embedding_cosine",
        "reasons": reasons,
        "score": round(best_sim, 4),
        "lexical_overlap": round(lex_ratio, 4),
    }


def verify_assessment_claims(
    rationale: str,
    evidence_refs: list[str],
    evidence_map: dict[str, str],
    *,
    invalid_refs: list[str] | None = None,
    use_semantic: bool = True,
) -> dict[str, Any]:
    """Verify all atomic sentences in an assessment rationale against cited passages."""
    claims = _split_claims(rationale)
    if invalid_refs:
        return {
            "verifier_version": VERIFIER_VERSION,
            "overall_status": "INVALID_CITATION",
            "entailed_count": 0,
            "contradicted_count": 0,
            "neutral_count": 0,
            "claim_results": [
                verify_single_claim(c, [], invalid_citation=True, use_semantic=False)
                for c in (claims or [rationale])
            ],
        }
    cited_texts = [evidence_map[r] for r in evidence_refs if r in evidence_map]
    results = [
        verify_single_claim(c, cited_texts, use_semantic=use_semantic)
        for c in (claims or [rationale])
    ]
    n_ent = sum(1 for r in results if r["status"] == "ENTAILED")
    n_con = sum(1 for r in results if r["status"] == "CONTRADICTED")
    n_neu = sum(1 for r in results if r["status"] == "NEUTRAL")
    n_unavail = sum(1 for r in results if r["status"] == "VERIFICATION_UNAVAILABLE")

    if n_con > 0:
        overall = "CONTRADICTED"
    elif n_unavail > 0 and n_ent == 0:
        overall = "VERIFICATION_UNAVAILABLE"
    elif not cited_texts:
        overall = "INSUFFICIENT_EVIDENCE"
    elif n_ent == len(results):
        overall = "ENTAILED"
    else:
        overall = "NEUTRAL"

    return {
        "verifier_version": VERIFIER_VERSION,
        "overall_status": overall,
        "entailed_count": n_ent,
        "contradicted_count": n_con,
        "neutral_count": n_neu,
        "claim_results": results,
    }
