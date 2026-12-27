"""Unit tests for abstain integrity, cross-company guard, EDGAR CIK resolution, and RSS/Atom parsing."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from packages.core import agents
from packages.core.contracts import WorkflowOutcome
from packages.core.events import MarketEvent
from packages.core.investigation import run_investigation
from packages.core.portfolio import Portfolio, Position
from packages.data.news import SafeRssNewsProvider
from packages.data.sec_edgar import resolve_ciks_from_sec


def test_supported_but_unloaded_issuer_abstains_without_llm_call(monkeypatch) -> None:
    """NKE is in the entity registry, but has zero indexed filings -> must ABSTAIN."""
    monkeypatch.setattr(agents, "retrieve_evidence", lambda *a, **k: ([], "", []))
    llm_called = {"count": 0}

    def _boom(*a, **k):
        llm_called["count"] += 1
        raise AssertionError("LLM must not be called when zero filings exist")

    monkeypatch.setattr(agents, "judge_severity", _boom)

    event = MarketEvent(
        headline="Nike cuts full-year guidance on China demand slowdown",
        timestamp=datetime(2026, 12, 1, tzinfo=timezone.utc),
        asset_class="Equities",
        sentiment_score=-0.5,
    )
    portfolio = Portfolio(
        name="User Book",
        is_fixture=False,
        positions=[Position(ticker="NKE", quantity=10, unit_price=80)],
    )
    report = run_investigation(event, portfolio)
    assert report.outcome == WorkflowOutcome.ABSTAIN
    assert report.drop_fraction is None
    assert report.severity_source == "abstain:no-evidence"
    assert report.price_source_label == "user-provided (not market data)"
    assert llm_called["count"] == 0


def test_cross_company_guard_never_drops_issuer_filter(monkeypatch) -> None:
    """Resolved AAPL headline must NEVER attach TSLA filings via fallback."""
    calls: list[str | None] = []

    def _fake_retrieve(query, ticker=None, candidates=None, top_k=None):
        calls.append(ticker)
        return ([], "", [])

    monkeypatch.setattr(agents, "retrieve_evidence", _fake_retrieve)
    event = MarketEvent(
        headline="Apple announces supplier audit findings",
        timestamp=datetime(2026, 12, 1, tzinfo=timezone.utc),
        asset_class="Equities",
        sentiment_score=-0.2,
    )
    portfolio = Portfolio(
        name="User Book",
        is_fixture=False,
        positions=[Position(ticker="AAPL", quantity=5, unit_price=200)],
    )
    report = run_investigation(event, portfolio)
    assert calls == ["AAPL"], f"Fallback dropped issuer filter: {calls}"
    assert report.evidence_provenance == []
    assert report.outcome == WorkflowOutcome.ABSTAIN


def test_resolve_ciks_from_sec_offline() -> None:
    sample = json.dumps(
        {
            "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
            "1": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA CORP"},
            "2": {"cik_str": 1318605, "ticker": "TSLA", "title": "Tesla, Inc."},
        }
    ).encode("utf-8")
    resolved = resolve_ciks_from_sec(["AAPL", "nvda", "MISSING"], raw_json=sample)
    assert resolved == {"AAPL": "320193", "NVDA": "1045810"}


def test_rss_and_atom_parsing_with_xxe_guard() -> None:
    rss_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Federal Reserve issues FOMC statement</title>
        <link>https://www.federalreserve.gov/newsevents/pressreleases/monetary20261216a.htm</link>
        <pubDate>Wed, 16 Dec 2026 19:00:00 GMT</pubDate>
      </item>
    </channel></rss>"""
    atom_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <title>8-K - Sample Issuer Inc. (0000320193)</title>
        <link rel="alternate" href="https://www.sec.gov/Archives/edgar/data/320193/example.htm"/>
        <updated>2026-12-26T16:30:00-05:00</updated>
      </entry>
    </feed>"""

    p_rss = SafeRssNewsProvider("https://www.federalreserve.gov/feeds/press_all.xml", ["www.federalreserve.gov"], source_id="rss:fed-press")
    rss_events = p_rss.parse_xml(rss_xml)
    assert len(rss_events) == 1
    assert rss_events[0].headline == "Federal Reserve issues FOMC statement"
    assert rss_events[0].source_id == "rss:fed-press"

    p_atom = SafeRssNewsProvider("https://www.sec.gov/cgi-bin/browse-edgar", ["www.sec.gov"], source_id="rss:sec-8k")
    atom_events = p_atom.parse_xml(atom_xml)
    assert len(atom_events) == 1
    assert "8-K" in atom_events[0].headline
    assert atom_events[0].source_url.startswith("https://www.sec.gov/")

    # XXE / DOCTYPE must be rejected.
    import pytest

    with pytest.raises(ValueError, match="DOCTYPE|ENTITY"):
        p_rss.parse_xml(b"<!DOCTYPE foo [<!ENTITY xxe 'bad'>]><rss/>")
