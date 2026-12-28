"""Real PostgreSQL integration tests for P0-01, P0-02 (RLS), P0-03, P0-04, P0-05, P0-06, P0-09, P0-13."""

from __future__ import annotations

import concurrent.futures
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from packages.core.auth import AuthService
from packages.core.contracts import Actor, PolicyVersion, Role, WorkflowOutcome
from packages.core.errors import ConflictError, IdempotencyMismatchError, InvalidTransitionError
from packages.core.events import MarketEvent
from packages.core.portfolio import Portfolio, Position
from packages.core.service import InvestigationService
from packages.core.severity import SeverityJudgment
from packages.db.connection import pooled_connection
from packages.db.control_plane import PostgresControlPlaneStore
from packages.db.migrate import verify_schema_compatible


def _portfolio(qty: str = "10") -> Portfolio:
    return Portfolio(
        name="HardeningBook",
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


@pytest.mark.integration
def test_p0_13_schema_compatible_under_runtime_role():
    ok, detail = verify_schema_compatible()
    assert ok is True, detail
    assert "migrations" in detail


@pytest.mark.integration
def test_p0_01_durable_job_roundtrip_claim_reclaim_and_fencing():
    store = PostgresControlPlaneStore()
    tenant = f"tenant-job-{uuid4().hex[:8]}"
    now = datetime.now(timezone.utc)
    job_id = str(uuid4())
    key = f"{tenant}:job:{uuid4().hex}"
    job = {
        "job_id": job_id,
        "idempotency_key": key,
        "owner_id": f"owner-{uuid4().hex[:6]}",
        "tenant_id": tenant,
        "status": "QUEUED",
        "attempts": 0,
        "max_attempts": 2,
        "request_json": {"headline": "Apple supply shock"},
        "request_fingerprint": "fp-abc-123",
        "job_type": "run_investigation",
        "cancel_requested": False,
        "worker_id": None,
        "lease_expires_at": None,
        "heartbeat_at": None,
        "fencing_token": 0,
        "next_retry_at": None,
        "status_history_json": [{"status": "QUEUED", "detail": "submitted", "at": now.isoformat()}],
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
    }
    saved, created = store.create_job(job)
    assert created is True
    assert saved["job_id"] == job_id

    # Same idempotency key with different payload must raise IdempotencyMismatchError.
    with pytest.raises(IdempotencyMismatchError):
        store.create_job({**job, "job_id": str(uuid4()), "request_fingerprint": "fp-different"})

    # Claim via FOR UPDATE SKIP LOCKED (SECURITY DEFINER) -- drain any prior queued test job.
    claimed = None
    for _ in range(20):
        c = store.claim_next_job(worker_id="worker-a", lease_seconds=5, now=now)
        if c is None:
            break
        if c["job_id"] == job_id:
            claimed = c
            break
        # Reclaim or ignore unrelated test rows cleanly.
        store.fail_job_fenced(
            job_id=c["job_id"], tenant_id=c["tenant_id"], fencing_token=c["fencing_token"],
            error_code="DrainOther", retryable=False,
        )
    assert claimed is not None
    assert claimed["worker_id"] == "worker-a"
    assert claimed["fencing_token"] == 1
    assert claimed["heartbeat_at"] is not None
    assert claimed["lease_expires_at"] is not None
    assert claimed["request_fingerprint"] == "fp-abc-123"
    assert len(claimed["status_history_json"]) == 2

    # Heartbeat works with current fencing token, fails with stale token.
    assert store.heartbeat_job_fenced(
        job_id=job_id, tenant_id=tenant, fencing_token=1, lease_seconds=5, now=now
    ) is True
    assert store.heartbeat_job_fenced(
        job_id=job_id, tenant_id=tenant, fencing_token=99, lease_seconds=5, now=now
    ) is False

    # Simulate worker crash & lease expiry -> reclaim requeues with backoff.
    expired_time = now + timedelta(seconds=30)
    reclaimed = store.reclaim_stale_jobs_db(now=expired_time)
    assert any(r["job_id"] == job_id and r["new_status"] == "QUEUED" for r in reclaimed)

    # Stale worker-a completion with old fencing_token=1 MUST BE REJECTED!
    assert store.complete_job_fenced(
        job_id=job_id, tenant_id=tenant, fencing_token=1, result_investigation_id="inv-stale"
    ) is False

    # Worker-b reclaims after backoff and completes with fencing_token=2.
    reclaim_time = expired_time + timedelta(seconds=10)
    claimed2 = None
    for _ in range(5):
        c = store.claim_next_job(worker_id="worker-b", lease_seconds=30, now=reclaim_time)
        if c is None:
            break
        if c["job_id"] == job_id:
            claimed2 = c
            break
    assert claimed2 is not None
    assert claimed2["fencing_token"] == 2
    assert store.complete_job_fenced(
        job_id=job_id, tenant_id=tenant, fencing_token=2, result_investigation_id="inv-fresh"
    ) is True

    final = store.get_job(job_id, tenant_id=tenant)
    assert final is not None
    assert final["status"] == "SUCCEEDED"
    assert final["result_investigation_id"] == "inv-fresh"


@pytest.mark.integration
def test_p0_02_rls_isolates_tenants_and_resets_pooled_connections():
    svc = InvestigationService.from_postgres()
    t_a = f"rls-a-{uuid4().hex[:8]}"
    t_b = f"rls-b-{uuid4().hex[:8]}"
    actor_a = Actor(actor_id=f"user-a-{uuid4().hex[:6]}", actor_type="user", role=Role.ANALYST, tenant_id=t_a)
    actor_b = Actor(actor_id=f"user-b-{uuid4().hex[:6]}", actor_type="user", role=Role.ANALYST, tenant_id=t_b)
    ev = MarketEvent(
        headline=f"Apple RLS probe {uuid4().hex[:6]}",
        timestamp=datetime.now(timezone.utc),
        asset_class="Equities",
        sentiment_score=-0.4,
        source_id="manual",
    )
    j = SeverityJudgment(
        drop_fraction=0.25,
        reason="Supply shock",
        source="fixture",
        evidence_refs=["ev_01"],
    )
    rec = svc.run_and_store_investigation(
        actor_a, ev, _portfolio(), judgment=j,
        evidence=[{"source_id": "doc-rls", "title": "AAPL", "content": "supply chain"}],
    )
    inv_id = rec["investigation_id"]

    # Direct SQL with NO app.tenant_id set -> FAIL CLOSED (0 rows).
    with pooled_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM investigations WHERE investigation_id = %s", (inv_id,))
            assert cur.fetchone()[0] == 0

    # Tenant A sees its own row.
    with pooled_connection(tenant_id=t_a) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM investigations WHERE investigation_id = %s", (inv_id,))
            assert cur.fetchone()[0] == 1

    # Pooled connection reused by Tenant B sees 0 rows (no leak!).
    with pooled_connection(tenant_id=t_b) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM investigations WHERE investigation_id = %s", (inv_id,))
            assert cur.fetchone()[0] == 0

    # Application layer also returns not found across tenants.
    with pytest.raises(KeyError):
        svc.get_investigation(actor_b, inv_id)

    # P0-06: Identical private event submitted by Tenant B succeeds cleanly without colliding with Tenant A.
    ev_b = MarketEvent(
        headline=ev.headline,
        timestamp=ev.timestamp,
        asset_class="Equities",
        sentiment_score=-0.4,
        source_id="manual",
    )
    _, created_b = svc.submit_event(actor_b, ev_b)
    assert created_b is True


@pytest.mark.integration
def test_p0_03_concurrent_conflicting_approvals_and_outbox():
    svc = InvestigationService.from_postgres()
    tenant = f"appr-{uuid4().hex[:8]}"
    analyst = Actor(actor_id=f"an-{uuid4().hex[:6]}", actor_type="user", role=Role.ANALYST, tenant_id=tenant)
    ap1 = Actor(actor_id=f"ap1-{uuid4().hex[:6]}", actor_type="user", role=Role.APPROVER, tenant_id=tenant)
    ap2 = Actor(actor_id=f"ap2-{uuid4().hex[:6]}", actor_type="user", role=Role.APPROVER, tenant_id=tenant)
    ev = MarketEvent(
        headline=f"Apple concurrent approval {uuid4().hex[:6]}",
        timestamp=datetime.now(timezone.utc),
        asset_class="Equities",
        sentiment_score=-0.6,
        source_id="manual",
    )
    j = SeverityJudgment(
        drop_fraction=0.35,
        reason="High shock",
        source="fixture",
        evidence_refs=["ev_01"],
    )
    rec = svc.run_and_store_investigation(
        analyst, ev, _portfolio(), judgment=j,
        evidence=[{"source_id": "doc-ap", "title": "AAPL", "content": "supply chain"}],
    )
    inv_id = rec["investigation_id"]
    assert rec["outcome"] == WorkflowOutcome.REVIEW_REQUIRED.value

    def _try(actor: Actor, decision: str) -> str:
        try:
            svc.record_approval(
                actor, inv_id, decision=decision, reason="Concurrent test", idempotency_key=uuid4().hex
            )
            return "ok"
        except (InvalidTransitionError, ConflictError):
            return "conflict"

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_try, ap1, "approve")
        f2 = pool.submit(_try, ap2, "reject")
        results = sorted([f1.result(), f2.result()])

    assert results == ["conflict", "ok"]

    # Outbox event written atomically in the same transaction (BE-13).
    with pooled_connection(tenant_id=tenant) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM outbox_events WHERE event_type='approval' AND payload_json->>'investigation_id' = %s",
                (inv_id,),
            )
            assert cur.fetchone()[0] == 1


@pytest.mark.integration
def test_p0_04_dual_control_policy_activation_persists_across_instances():
    svc1 = InvestigationService.from_postgres()
    admin1 = Actor(actor_id=f"adm1-{uuid4().hex[:6]}", actor_type="user", role=Role.ADMIN, tenant_id="default")
    admin2 = Actor(actor_id=f"adm2-{uuid4().hex[:6]}", actor_type="user", role=Role.ADMIN, tenant_id="default")
    ver = f"dual-pol-{uuid4().hex[:8]}"
    pol = PolicyVersion(version=ver, author=admin1.actor_id, description="Dual control test")
    prop = svc1.propose_policy_change(admin1, pol, reason="Tighten thresholds")

    # Self-approval MUST fail.
    with pytest.raises(PermissionError, match="Dual control"):
        svc1.approve_policy_change(admin1, prop["request_id"], decision="approve", decision_reason="Self approve")

    # Independent approval activates durably.
    res = svc1.approve_policy_change(admin2, prop["request_id"], decision="approve", decision_reason="Reviewed")
    assert res["status"] == "ACTIVE"

    # Fresh instance sees the activated policy immediately from Postgres.
    svc2 = InvestigationService.from_postgres()
    assert svc2.active_policy.version == ver


@pytest.mark.integration
def test_p0_09_auth_version_and_disable_immediately_revoke_session():
    if os.getenv("VERIDICT_SKIP_AUTH_TEST") == "1":
        pytest.skip("Skipped by env")
    store = PostgresControlPlaneStore()
    auth = AuthService(user_store=store, session_store=store)
    uname = f"liveauth-{uuid4().hex[:8]}"
    user = auth.create_user(username=uname, password="StrongPassword!123", role=Role.ANALYST, tenant_id="default")
    res = auth.authenticate(uname, "StrongPassword!123")
    assert res is not None
    raw_token, _ = res
    assert auth.resolve_session(raw_token) is not None

    # Rotating auth_version invalidates the live session immediately.
    store.bump_auth_version(user.user_id)
    assert auth.resolve_session(raw_token) is None

    # Fresh login works, then disabling user immediately invalidates it too.
    res2 = auth.authenticate(uname, "StrongPassword!123")
    assert res2 is not None
    raw_token2, _ = res2
    assert auth.resolve_session(raw_token2) is not None
    store.set_user_active(user.user_id, False)
    assert auth.resolve_session(raw_token2) is None
