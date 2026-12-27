"""Offline unit tests for market_data adapters and hybrid search OR-query builder."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from packages.core.contracts import DataQuality, FxSnapshot, PriceSnapshot
from packages.data import market_data as md
from packages.db.search import build_or_tsquery


def test_build_or_tsquery_uses_or_and_filters_stopwords() -> None:
    tsq = build_or_tsquery("The Apple faces new supply chain sanctions amid tariffs")
    assert tsq is not None
    assert " | " in tsq
    tokens = tsq.split(" | ")
    assert "apple" in tokens
    assert "sanctions" in tokens
    assert "the" not in tokens
    assert "new" not in tokens
    assert "amid" not in tokens


def test_build_or_tsquery_empty_returns_none() -> None:
    assert build_or_tsquery("the and for !!!") is None


def test_in_memory_market_data_and_fx_providers() -> None:
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    price_snap = PriceSnapshot(
        ticker="AAPL",
        price=Decimal("225.50"),
        currency="USD",
        provider="unit-test",
        quote_time=now,
        observed_at=now,
        data_quality=DataQuality.LIVE,
        is_fixture=False,
    )
    mp = md.InMemoryMarketDataProvider([price_snap])
    assert mp.get_price("AAPL", as_of=now) == price_snap
    assert mp.get_price("TSLA", as_of=now) is None

    fx_snap = FxSnapshot(
        base_currency="EUR",
        quote_currency="USD",
        rate=Decimal("1.08"),
        provider="unit-test",
        quote_time=now,
        observed_at=now,
        data_quality=DataQuality.LIVE,
        is_fixture=False,
    )
    fp = md.InMemoryFxRateProvider([fx_snap])
    assert fp.get_rate("EUR", "USD", as_of=now) == fx_snap
    assert fp.get_rate("GBP", "USD", as_of=now) is None


def test_stooq_disabled_by_default() -> None:
    provider = md.DelayedStooqPrototypeProvider(enabled=False)
    assert provider.get_price("AAPL") is None


def test_stooq_csv_parsing_and_nd_handling(monkeypatch) -> None:
    csv_ok = b"Symbol,Date,Time,Open,High,Low,Close,Volume\nAAPL.US,2026-12-01,22:00:00,220,226,219,225.25,1000\n"
    monkeypatch.setattr(md, "fetch_allowlisted_bytes", lambda *a, **k: (csv_ok, "text/csv", "https://stooq.com"))
    provider = md.DelayedStooqPrototypeProvider(enabled=True)
    snap = provider.get_price("AAPL")
    assert snap is not None
    assert snap.price == Decimal("225.25")
    assert snap.data_quality == DataQuality.DELAYED
    assert snap.is_fixture is False
    assert snap.is_delayed is True

    csv_nd = b"Symbol,Date,Time,Open,High,Low,Close,Volume\nBAD.US,N/D,N/D,N/D,N/D,N/D,N/D,N/D\n"
    monkeypatch.setattr(md, "fetch_allowlisted_bytes", lambda *a, **k: (csv_nd, "text/csv", "https://stooq.com"))
    assert provider.get_price("BAD") is None


def test_check_watched_market_moves_respects_flag(monkeypatch) -> None:
    monkeypatch.delenv("VERIDICT_MARKET_ADAPTER_ENABLED", raising=False)
    assert md.check_watched_market_moves() == 0
