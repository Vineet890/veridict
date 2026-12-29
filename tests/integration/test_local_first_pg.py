"""Real PostgreSQL integration tests for migration 0014 (user_mfa & backtest_runs RLS)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest

from packages.core.enterprise_iam import IdentityError, TotpMfaService
from packages.core.local_mfa import LocalMfaManager
from packages.db.connection import pooled_connection

pytestmark = pytest.mark.integration


def test_user_mfa_postgres_persistence_replay_and_recovery_hash() -> None:
    uid = f"mfa-test-{uuid.uuid4().hex[:8]}"
    uname = f"u_{uid}"
    token_hash = f"th-{uuid.uuid4().hex}"
    totp = TotpMfaService()
    t0 = 1_750_000_000.0

    with pooled_connection() as conn:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO users (id, username, password_hash, role, tenant_id, is_active)
                    VALUES (%s, %s, 'not-a-login-hash', 'analyst', 'default', TRUE)
                    """,
                    (uid, uname),
                )
                cur.execute(
                    """
                    INSERT INTO auth_sessions (
                        token_hash, user_id, username, role, tenant_id,
                        csrf_token, expires_at, revoked, max_expires_at
                    ) VALUES (%s, %s, %s, 'analyst', 'default', 'csrf', now() + interval '1 hour', FALSE, now() + interval '2 hour')
                    """,
                    (token_hash, uid, uname),
                )

    try:
        mgr1 = LocalMfaManager(use_postgres=True)
        enr = mgr1.enroll(uid, uname)
        raw_rc = enr["recovery_codes"][0]

        # Recovery codes must NOT be stored in plaintext.
        with pooled_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT recovery_hashes_json FROM user_mfa WHERE user_id = %s", (uid,))
            stored_json = json.dumps(cur.fetchone()[0])
            assert raw_rc not in stored_json
            assert raw_rc.replace("-", "") not in stored_json

        code = totp.current_code(enr["secret_b32"], now_ts=t0)
        res = mgr1.confirm(uid, code, session_token_hash=token_hash, now_ts=t0)
        assert res["enabled"] is True

        # Replay blocked even on a brand-new manager instance (DB-persisted step).
        mgr2 = LocalMfaManager(use_postgres=True)
        with pytest.raises(IdentityError):
            mgr2.verify(uid, code, session_token_hash=token_hash, now_ts=t0)

        # auth_sessions updated with mfa_verified_at and amr=["pwd","mfa"].
        with pooled_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT mfa_verified_at, auth_methods FROM auth_sessions WHERE token_hash = %s",
                (token_hash,),
            )
            mfa_at, amr = cur.fetchone()
            assert mfa_at is not None
            assert amr == ["pwd", "mfa"]

        # Recovery code works once, then rejected.
        rec_ok = mgr2.verify(uid, raw_rc, now_ts=t0 + 60)
        assert rec_ok["method"] == "recovery_code"
        with pytest.raises(IdentityError):
            mgr2.verify(uid, raw_rc, now_ts=t0 + 60)
    finally:
        with pooled_connection() as conn:
            with conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM auth_sessions WHERE token_hash = %s", (token_hash,))
                    cur.execute("DELETE FROM users WHERE id = %s", (uid,))


def test_backtest_runs_rls_tenant_isolation() -> None:
    run_id = f"bt-{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc)
    with pooled_connection(tenant_id="tenant-a") as conn:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO backtest_runs (
                        run_id, tenant_id, dataset_version, as_of_cutoff,
                        is_synthetic, config_json, metrics_json, baseline_json
                    ) VALUES (%s, 'tenant-a', 'syn-v1', %s, TRUE, '{}'::jsonb, '{}'::jsonb, '{}'::jsonb)
                    """,
                    (run_id, now),
                )

    with pooled_connection(tenant_id="tenant-a") as conn, conn.cursor() as cur:
        cur.execute("SELECT run_id FROM backtest_runs WHERE run_id = %s", (run_id,))
        assert cur.fetchone() is not None

    with pooled_connection(tenant_id="tenant-b") as conn, conn.cursor() as cur:
        cur.execute("SELECT run_id FROM backtest_runs WHERE run_id = %s", (run_id,))
        assert cur.fetchone() is None


def test_concurrent_workers_never_double_claim_job() -> None:
    """Simulated two-replica worker claim test against real Postgres FOR UPDATE SKIP LOCKED."""
    import concurrent.futures

    jid = f"job-mr-{uuid.uuid4().hex[:8]}"
    tenant = f"mr-{uuid.uuid4().hex[:6]}"
    with pooled_connection(tenant_id=tenant) as conn:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO investigation_jobs (
                        job_id, tenant_id, owner_id, idempotency_key, status,
                        request_json, max_attempts
                    ) VALUES (%s, %s, 'mr-user', %s, 'QUEUED', '{}'::jsonb, 3)
                    """,
                    (jid, tenant, f"idem-{jid}"),
                )

    def _try_claim(worker_name: str) -> str | None:
        with pooled_connection() as conn:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT job_id FROM veridict_claim_next_job(%s, 30, now())",
                        (worker_name,),
                    )
                    row = cur.fetchone()
                    return str(row[0]) if row else None

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_try_claim, "worker-a")
        f2 = pool.submit(_try_claim, "worker-b")
        claimed = [r for r in (f1.result(), f2.result()) if r == jid]

    assert len(claimed) <= 1
    with pooled_connection(tenant_id=tenant) as conn:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE investigation_jobs SET status = 'CANCELLED' WHERE job_id = %s",
                    (jid,),
                )
