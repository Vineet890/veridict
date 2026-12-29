"""Real PostgreSQL integration tests for BE-10 keyset cursor pagination and BE-13 outbox drain."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from packages.core.contracts import Actor, Role
from packages.core.events import MarketEvent
from packages.core.pagination import decode_cursor, encode_cursor
from packages.core.portfolio import Portfolio, Position
from packages.core.service import InvestigationService
from packages.core.severity import SeverityJudgment
from packages.db.connection import pooled_connection
from packages.db.control_plane import PostgresControlPlaneStore


@pytest.mark.integration
def test_be_10_cursor_pagination_and_be_13_outbox_drain():
    svc = InvestigationService.from_postgres()
    store = PostgresControlPlaneStore()
    tenant = f"final-{uuid4().hex[:8]}"
    analyst = Actor(actor_id=f"an-{uuid4().hex[:6]}", actor_type="user", role=Role.ANALYST, tenant_id=tenant)
    approver = Actor(actor_id=f"ap-{uuid4().hex[:6]}", actor_type="user", role=Role.APPROVER, tenant_id=tenant)
    book = Portfolio(
        name="FinalBook",
        positions=[Position(ticker="AAPL", quantity=Decimal("10"), unit_price=Decimal("200"))],
    )
    created_ids: list[str] = []
    for idx in range(3):
        ev = MarketEvent(
            headline=f"Apple cursor test {idx} {uuid4().hex[:6]}",
            timestamp=datetime.now(timezone.utc),
            asset_class="Equities",
            sentiment_score=-0.3,
            source_id="manual",
        )
        rec = svc.run_and_store_investigation(
            analyst,
            ev,
            book,
            judgment=SeverityJudgment(drop_fraction=0.25, reason="r", source="test:f"),
            evidence=[{"source_id": "doc-c", "title": "AAPL", "content": "supply chain"}],
        )
        created_ids.append(rec["investigation_id"])

    # Page 1: limit=2
    page1 = svc.list_investigations(analyst, limit=2)
    assert len(page1) == 2
    cursor_tok = encode_cursor(page1[-1]["created_at"], page1[-1]["investigation_id"])
    page2 = svc.list_investigations(analyst, limit=2, before_cursor=decode_cursor(cursor_tok))
    assert len(page2) == 1
    seen = {r["investigation_id"] for r in page1 + page2}
    assert seen == set(created_ids)

    # Approve one record -> transactional outbox row created -> drain publishes idempotently.
    svc.record_approval(
        approver, created_ids[0], decision="approve", reason="Looks good", idempotency_key=uuid4().hex
    )
    first_drain = store.drain_outbox_events(tenant_id=tenant)
    assert first_drain == 1
    second_drain = store.drain_outbox_events(tenant_id=tenant)
    assert second_drain == 0

    with pooled_connection(tenant_id=tenant) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT status FROM outbox_events WHERE tenant_id = %s AND event_type = 'approval'",
                (tenant,),
            )
            assert cur.fetchone()[0] == "PUBLISHED"
