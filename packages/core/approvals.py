"""Explicit transactional approval state machine and request-fingerprint helpers."""

from __future__ import annotations

import hashlib
from typing import Any, Literal

from packages.core.contracts import WorkflowOutcome, canonical_json_bytes
from packages.core.errors import InvalidTransitionError

Decision = Literal["approve", "reject", "request_more_evidence"]

# Explicit transition matrix: (prior_outcome, decision) -> (resulting_outcome, new_status)
# Terminal outcomes (APPROVED, REJECTED) cannot be transitioned in place.
# ABSTAIN cannot be directly approved; it must be rejected or sent for more evidence.
ALLOWED_TRANSITIONS: dict[tuple[WorkflowOutcome, Decision], tuple[WorkflowOutcome, str]] = {
    (WorkflowOutcome.REVIEW_REQUIRED, "approve"): (WorkflowOutcome.APPROVED, "APPROVED"),
    (WorkflowOutcome.REVIEW_REQUIRED, "reject"): (WorkflowOutcome.REJECTED, "REJECTED"),
    (WorkflowOutcome.REVIEW_REQUIRED, "request_more_evidence"): (
        WorkflowOutcome.REVIEW_REQUIRED,
        "MORE_EVIDENCE_REQUESTED",
    ),
    (WorkflowOutcome.NO_ESCALATION, "approve"): (WorkflowOutcome.APPROVED, "APPROVED"),
    (WorkflowOutcome.NO_ESCALATION, "reject"): (WorkflowOutcome.REJECTED, "REJECTED"),
    (WorkflowOutcome.NO_ESCALATION, "request_more_evidence"): (
        WorkflowOutcome.REVIEW_REQUIRED,
        "MORE_EVIDENCE_REQUESTED",
    ),
    (WorkflowOutcome.ABSTAIN, "reject"): (WorkflowOutcome.REJECTED, "REJECTED"),
    (WorkflowOutcome.ABSTAIN, "request_more_evidence"): (
        WorkflowOutcome.REVIEW_REQUIRED,
        "MORE_EVIDENCE_REQUESTED",
    ),
}

TERMINAL_OUTCOMES = frozenset({WorkflowOutcome.APPROVED, WorkflowOutcome.REJECTED})


def validate_approval_transition(
    prior_outcome: WorkflowOutcome,
    decision: Decision,
) -> tuple[WorkflowOutcome, str]:
    """Return (resulting_outcome, new_status) or raise InvalidTransitionError."""
    if prior_outcome in TERMINAL_OUTCOMES:
        raise InvalidTransitionError(
            f"Investigation is already in terminal outcome {prior_outcome.value}; "
            "reopen via a new revision instead of mutating history."
        )
    target = ALLOWED_TRANSITIONS.get((prior_outcome, decision))
    if target is None:
        raise InvalidTransitionError(
            f"Decision {decision!r} is not permitted from outcome {prior_outcome.value}."
        )
    return target


def canonical_request_fingerprint(
    *,
    tenant_id: str,
    scope: str,
    payload: Any,
) -> str:
    """Compute a deterministic SHA-256 fingerprint binding tenant, scope, and full canonical payload."""
    canonical = canonical_json_bytes(
        {
            "tenant_id": tenant_id,
            "scope": scope,
            "payload": payload,
        }
    )
    return hashlib.sha256(canonical).hexdigest()
