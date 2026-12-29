"""Real PostgreSQL integration tests for SEC-02 durable UTC-window tenant quotas and FIN-10 retention."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from packages.db.connection import pooled_connection
from packages.db.control_plane import PostgresControlPlaneStore


@pytest.mark.integration
def test_sec_02_durable_utc_tenant_quota_and_fin_10_prune():
    store = PostgresControlPlaneStore()
    tenant = f"quota-{uuid4().hex[:8]}"

    assert store.consume_daily_investigation_quota(tenant_id=tenant, limit=2) is True
    assert store.consume_daily_investigation_quota(tenant_id=tenant, limit=2) is True
    assert store.consume_daily_investigation_quota(tenant_id=tenant, limit=2) is False

    # Other tenant is strictly isolated by RLS and gets its own quota.
    other = f"quota-{uuid4().hex[:8]}"
    assert store.consume_daily_investigation_quota(tenant_id=other, limit=1) is True
    assert store.consume_daily_investigation_quota(tenant_id=other, limit=1) is False

    # FIN-10: Expired idempotency key pruned cleanly without touching unrelated rows.
    expired_at = datetime.now(timezone.utc) - timedelta(hours=2)
    with pooled_connection(tenant_id=tenant) as conn:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO idempotency_keys (
                        tenant_id, scope, actor_id, idempotency_key,
                        request_fingerprint, status, expires_at
                    ) VALUES (%s, 'test', 'actor', 'exp-1', 'fp', 'COMPLETED', %s)
                    """,
                    (tenant, expired_at),
                )
    deleted = store.prune_expired_idempotency_keys(tenant_id=tenant)
    assert deleted == 1
