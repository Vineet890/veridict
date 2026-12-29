"""Unit tests for SEC-03, SEC-09, BE-05 OpenAPI contract, FIN-04/05, AI-13, and AI-15."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from packages.core.auth import AuthService
from packages.core.config import Settings, validate_required_secrets
from packages.core.contracts import (
    DataQuality,
    FxSnapshot,
    PortfolioSnapshot,
    PositionSnapshot,
    PriceSnapshot,
    Role,
)
from packages.core.entities import MAPPING_VERSION
from packages.core.events import MarketEvent
from packages.core.llm import _SlidingRateLimiter
from packages.core.portfolio import Portfolio, Position, compute_consequence
from packages.core.service import InvestigationService
from packages.core.severity import SeverityJudgment
from services.api.main import create_app


def test_sec_03_rejects_placeholder_and_short_production_secrets(monkeypatch):
    prod = Settings(env="production")
    monkeypatch.setenv("DATABASE_URL", "postgresql://runtime:realpass@db:5432/veridict")
    monkeypatch.setenv("VERIDICT_SESSION_SECRET", "REPLACE_WITH_RANDOM_SECRET")
    monkeypatch.setenv("VERIDICT_AUDIT_SIGNING_KEY", "short")
    with pytest.raises(RuntimeError, match="placeholder"):
        validate_required_secrets(prod)

    monkeypatch.setenv("VERIDICT_SESSION_SECRET", "a" * 32)
    with pytest.raises(RuntimeError, match="too short"):
        validate_required_secrets(prod)

    monkeypatch.setenv("VERIDICT_AUDIT_SIGNING_KEY", "b" * 32)
    validate_required_secrets(prod)


def test_sec_09_tenant_audit_view_isolates_tenants_and_omits_raw_payloads():
    svc = InvestigationService()
    auth = AuthService()
    t1_an = auth.create_user(username="t1an", password="Password!1", role=Role.ANALYST, tenant_id="t1").to_actor()
    t2_an = auth.create_user(username="t2an", password="Password!1", role=Role.ANALYST, tenant_id="t2").to_actor()
    auth.create_user(username="t1ap", password="Password!1", role=Role.APPROVER, tenant_id="t1")
    tok_ap, _ = auth.authenticate("t1ap", "Password!1")
    book = Portfolio(name="B", positions=[Position(ticker="AAPL", quantity=Decimal("10"), unit_price=Decimal("100"))])
    ev = MarketEvent(headline="Apple risk event", timestamp=datetime.now(timezone.utc), asset_class="Equities", sentiment_score=-0.3)
    j = SeverityJudgment(drop_fraction=0.1, reason="r", source="test:f")
    r1 = svc.run_and_store_investigation(t1_an, ev, book, judgment=j, evidence=[{"source_id": "s1", "content": "c"}])
    r2 = svc.run_and_store_investigation(t2_an, ev, book, judgment=j, evidence=[{"source_id": "s1", "content": "c"}])

    app = create_app(settings=Settings(env="test"), auth_service=auth, investigation_service=svc)
    client = TestClient(app)
    resp = client.get("/audit/events/tenant", headers={"Authorization": f"Bearer {tok_ap}"})
    assert resp.status_code == 200
    body = resp.json()
    ids = {i["investigation_id"] for i in body["items"]}
    assert r1["investigation_id"] in ids
    assert r2["investigation_id"] not in ids
    assert all("payload" not in i for i in body["items"])


def test_be_05_openapi_schema_exposes_versioned_routes():
    app = create_app(
        settings=Settings(env="development"),
        auth_service=AuthService(),
        investigation_service=InvestigationService(),
    )
    schema = app.openapi()
    paths = schema["paths"]
    for p in (
        "/v1/investigations",
        "/v1/investigations/jobs",
        "/v1/investigations/{investigation_id}/approvals",
        "/v1/policies/proposals",
        "/v1/audit/events/tenant",
        "/v1/events/stream",
    ):
        assert p in paths


def test_fin_04_and_fin_05_fx_missing_and_future_snapshot_rejected():
    now = datetime.now(timezone.utc)
    snap = PortfolioSnapshot(
        portfolio_name="FXBook",
        base_currency="USD",
        as_of=now,
        source="manual",
        is_fixture=False,
        positions=[PositionSnapshot(ticker="SAP", quantity=Decimal("10"), currency="EUR", instrument_type="equity")],
    )
    future_price = PriceSnapshot(
        ticker="SAP", price=Decimal("150"), currency="EUR", provider="test",
        quote_time=now + timedelta(hours=2), observed_at=now + timedelta(hours=2),
        data_quality=DataQuality.LIVE,
    )
    calc_future = compute_consequence(
        portfolio_snapshot=snap, affected_tickers=["SAP"], impact_fraction=0.1,
        as_of=now, price_snapshots=[future_price], fx_snapshots=[],
    )
    assert calc_future.data_issues

    valid_price = PriceSnapshot(
        ticker="SAP", price=Decimal("150"), currency="EUR", provider="test",
        quote_time=now - timedelta(minutes=5), observed_at=now - timedelta(minutes=5),
        data_quality=DataQuality.LIVE,
    )
    calc_no_fx = compute_consequence(
        portfolio_snapshot=snap, affected_tickers=["SAP"], impact_fraction=0.1,
        as_of=now, price_snapshots=[valid_price], fx_snapshots=[],
    )
    assert any("FX" in msg for msg in calc_no_fx.data_issues)

    fx = FxSnapshot(
        base_currency="EUR", quote_currency="USD", rate=Decimal("1.10"), provider="test",
        quote_time=now - timedelta(minutes=5), observed_at=now - timedelta(minutes=5),
        data_quality=DataQuality.LIVE,
    )
    calc_ok = compute_consequence(
        portfolio_snapshot=snap, affected_tickers=["SAP"], impact_fraction=0.1,
        as_of=now, price_snapshots=[valid_price], fx_snapshots=[fx],
    )
    assert not calc_ok.data_issues
    assert calc_ok.expected_loss == Decimal("165.00")


def test_ai_13_and_ai_15_rate_limiter_and_registry_version():
    assert MAPPING_VERSION == "sec-cik-registry-v2"
    lim = _SlidingRateLimiter(2, provider="unit")
    lim.acquire()
    lim.acquire()
    with pytest.raises(Exception, match="rate limit"):
        lim.acquire()
