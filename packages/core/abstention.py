"""Structured assessment eligibility & abstention taxonomy (finalai.md §9).

Separates distinct non-assessment and degraded reasons instead of collapsing
everything into a single opaque `ABSTAIN` flag. Never relies on uncalibrated
self-reported LLM confidence alone.
"""

from __future__ import annotations

from typing import Literal

EligibilityReason = Literal[
    "valid_assessment",
    "insufficient_evidence",
    "unsupported_issuer",
    "conflicting_evidence",
    "provider_unavailable",
    "rate_limited",
    "invalid_structured_output",
    "verification_unavailable",
    "security_review",
    "model_abstain",
]


def classify_eligibility(
    *,
    resolution_status: str,
    evidence_count: int,
    source_conflict: bool = False,
    injection_suspected: bool = False,
    fallback_reason: str | None = None,
    model_abstained: bool = False,
    invalid_citations: bool = False,
    claim_status: str | None = None,
) -> EligibilityReason:
    """Deterministic priority-ordered eligibility classifier."""
    if injection_suspected:
        return "security_review"
    if resolution_status in {"UNRESOLVED", "AMBIGUOUS"}:
        return "unsupported_issuer"
    if invalid_citations:
        return "invalid_structured_output"
    if evidence_count == 0:
        return "insufficient_evidence"
    if source_conflict or claim_status == "CONTRADICTED":
        return "conflicting_evidence"
    if fallback_reason:
        low = fallback_reason.lower()
        if "rate" in low or "429" in low or "circuit" in low or "quota" in low:
            return "rate_limited"
        if "schema" in low or "json" in low or "validation" in low:
            return "invalid_structured_output"
        return "provider_unavailable"
    if claim_status == "VERIFICATION_UNAVAILABLE":
        return "verification_unavailable"
    if model_abstained:
        return "model_abstain"
    return "valid_assessment"
