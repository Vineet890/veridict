"""Offline unit tests for P0-03, P0-05, P0-08, P0-12, BE-06, and BE-11."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from packages.core.approvals import (
    canonical_request_fingerprint,
    validate_approval_transition,
)
from packages.core.auth import AuthService
from packages.core.config import Settings
from packages.core.contracts import Actor, Role, WorkflowOutcome
from packages.core.errors import ConflictError, IdempotencyMismatchError, InvalidTransitionError
from packages.core.events import MarketEvent
from packages.core.portfolio import Portfolio, Position
from packages.core.replay import exact_replay
from packages.core.service import InvestigationService
from packages.core.severity import SeverityJudgment
from services.api.main import create_app


def _sample_portfolio(qty: str = "10") -> Portfolio:
    return Portfolio(
        name="UnitBook",
        positions=[
            Position(
                ticker="AAPL",
                quantity=Decimal(qty),
                unit_price=Decimal("200"),
                currency="USD",
            )
        ],
        is_fixture=True,
    )


def test_p0_03_approval_transition_matrix():
    assert validate_approval_transition(WorkflowOutcome.REVIEW_REQUIRED, "approve") == (
        WorkflowOutcome.APPROVED,
        "APPROVED",
    )
    assert validate_approval_transition(WorkflowOutcome.REVIEW_REQUIRED, "reject") == (
        WorkflowOutcome.REJECTED,
        "REJECTED",
    )
    assert validate_approval_transition(WorkflowOutcome.ABSTAIN, "request_more_evidence") == (
        WorkflowOutcome.REVIEW_REQUIRED,
        "MORE_EVIDENCE_REQUESTED",
    )
    with pytest.raises(InvalidTransitionError):
        validate_approval_transition(WorkflowOutcome.ABSTAIN, "approve")
    with pytest.raises(InvalidTransitionError):
        validate_approval_transition(WorkflowOutcome.APPROVED, "reject")
    with pytest.raises(InvalidTransitionError):
        validate_approval_transition(WorkflowOutcome.REJECTED, "approve")


def test_p0_05_canonical_fingerprint_and_idempotency_mismatch():
    fp1 = canonical_request_fingerprint(
        tenant_id="t1", scope="investigation.create", payload={"qty": "10"}
    )
    fp2 = canonical_request_fingerprint(
        tenant_id="t1", scope="investigation.create", payload={"qty": "11"}
    )
    assert fp1 != fp2

    svc = InvestigationService()
    analyst = Actor(actor_id="a1", actor_type="user", role=Role.ANALYST, tenant_id="t1")
    approver = Actor(actor_id="ap1", actor_type="user", role=Role.APPROVER, tenant_id="t1")
    ev = MarketEvent(
        headline="Apple supply disruption",
        timestamp=datetime.now(timezone.utc),
        asset_class="Equities",
        sentiment_score=-0.5,
        source_id="manual",
    )
    j = SeverityJudgment(
        drop_fraction=0.25,
        reason="Supply shock",
        source="fixture",
        evidence_refs=["ev_01"],
    )
    evidence = [{"source_id": "doc-aapl-1", "title": "AAPL 10-K", "content": "supply chain risk"}]

    rec1 = svc.run_and_store_investigation(
        analyst, ev, _sample_portfolio("10"), judgment=j, evidence=evidence, idempotency_key="same-key"
    )
    rec2 = svc.run_and_store_investigation(
        analyst, ev, _sample_portfolio("10"), judgment=j, evidence=evidence, idempotency_key="same-key"
    )
    assert rec1["investigation_id"] == rec2["investigation_id"]

    with pytest.raises(IdempotencyMismatchError):
        svc.run_and_store_investigation(
            analyst, ev, _sample_portfolio("25"), judgment=j, evidence=evidence, idempotency_key="same-key"
        )

    # Stale expected_version rejected with ConflictError.
    with pytest.raises(ConflictError):
        svc.record_approval(
            approver,
            rec1["investigation_id"],
            decision="approve",
            reason="Reviewed",
            idempotency_key="ap-stale",
            expected_version=99,
        )


def test_p0_12_exact_replay_honors_manifest_flags():
    record = {
        "investigation_id": "inv-manifest-1",
        "outcome": WorkflowOutcome.ABSTAIN.value,
        "machine_outcome": WorkflowOutcome.ABSTAIN.value,
        "expected_loss": "0.00",
        "portfolio": _sample_portfolio("10").model_dump(mode="json"),
        "affected_tickers": ["AAPL"],
        "drop_fraction": 0.25,
        "model_abstained": False,
        "fallback_used": False,
        "resolution_status": "RESOLVED",
        "evidence": [{"source_id": "doc-1"}],
        "execution_manifest": {
            "policy_flags": ["SOURCE_CONFLICT", "INVALID_CITATIONS"],
            "invalid_citations": True,
            "source_conflict": True,
            "retrieval_failed": False,
            "injection_suspected": False,
        },
    }
    run = exact_replay(record)
    assert run.exact_match is True
    assert run.replay_outcome == WorkflowOutcome.ABSTAIN


def test_be_11_unknown_policy_version_rejected_on_reevaluate():
    svc = InvestigationService()
    analyst = Actor(actor_id="a1", actor_type="user", role=Role.ANALYST, tenant_id="t1")
    ev = MarketEvent(
        headline="Apple supply shock",
        timestamp=datetime.now(timezone.utc),
        asset_class="Equities",
        sentiment_score=-0.5,
        source_id="manual",
    )
    j = SeverityJudgment(
        drop_fraction=0.10,
        reason="Supply shock",
        source="fixture",
        evidence_refs=["ev_01"],
    )
    rec = svc.run_and_store_investigation(
        analyst,
        ev,
        _sample_portfolio("10"),
        judgment=j,
        evidence=[{"source_id": "doc-1", "title": "AAPL", "content": "supply chain"}],
    )
    with pytest.raises(KeyError, match="does-not-exist"):
        svc.replay_investigation(
            analyst,
            rec["investigation_id"],
            mode="re_evaluate",
            policy_version="does-not-exist",
        )


def test_be_06_cors_preflight_allows_delete_and_custom_headers():
    settings = Settings(env="test", cors_origins=["http://127.0.0.1:5173"])
    app = create_app(settings=settings, auth_service=AuthService(), investigation_service=InvestigationService())
    client = TestClient(app)
    resp = client.options(
        "/investigations",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": "X-Client-Type, Idempotency-Key",
        },
    )
    assert resp.status_code == 200
    allow_methods = resp.headers.get("access-control-allow-methods", "")
    allow_headers = resp.headers.get("access-control-allow-headers", "").lower()
    assert "DELETE" in allow_methods
    assert "x-client-type" in allow_headers
    assert "idempotency-key" in allow_headers
