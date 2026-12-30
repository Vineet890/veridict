from datetime import datetime, timezone
from decimal import Decimal

from packages.core import agents
from packages.core.audit import AuditLog
from packages.core.config import get_settings
from packages.core.contracts import Actor, Role
from packages.core.events import MarketEvent
from packages.core.investigation import run_investigation
from packages.core.portfolio import Portfolio, Position
from packages.core.severity import SeverityJudgment
from packages.core.service import InvestigationService

FIXED = SeverityJudgment(drop_fraction=0.10, reason="test fixture", source="test:fixed")

EVIDENCE = [
    {
        "id": 1,
        "content": "Supply chain sanctions could reduce revenue.",
        "section": "Item 1A. Risk Factors",
        "source_id": "sec:test",
        "title": "Test Filing",
        "metadata": {"ticker": "AAPL"},
        "rerank_score": 1.0,
    }
]


def make_inputs(headline: str):
    event = MarketEvent(
        headline=headline,
        timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
        asset_class="Equities",
        sentiment_score=-0.5,
    )
    portfolio = Portfolio(
        name="Test Book",
        positions=[
            Position(ticker="AAPL", quantity=10, unit_price=200),
            Position(ticker="TSLA", quantity=5, unit_price=100),
        ],
    )
    return event, portfolio


def test_apple_event_loss():
    event, portfolio = make_inputs("Apple faces sanctions")
    report = run_investigation(event, portfolio, judgment=FIXED, evidence=EVIDENCE)
    assert report.affected_tickers == ["AAPL"]
    assert report.expected_loss == Decimal("200.00")


def test_fed_event_hits_all_tickers():
    event, portfolio = make_inputs("Fed raises rates sharply")
    report = run_investigation(event, portfolio, judgment=FIXED, evidence=EVIDENCE)
    assert report.affected_tickers == ["AAPL", "TSLA"]
    assert report.expected_loss == Decimal("250.00")


def test_investigation_writes_verifiable_record():
    event, portfolio = make_inputs("Apple faces sanctions")
    log = AuditLog()
    run_investigation(event, portfolio, log, judgment=FIXED, evidence=EVIDENCE)
    assert len(log.records) == 1
    assert log.verify() is True


def test_replay_produces_identical_hash():
    event, portfolio = make_inputs("Apple faces sanctions")
    log_a, log_b = AuditLog(), AuditLog()
    run_investigation(event, portfolio, log_a, judgment=FIXED, evidence=EVIDENCE)
    run_investigation(event, portfolio, log_b, judgment=FIXED, evidence=EVIDENCE)
    assert log_a.records[0].record_hash == log_b.records[0].record_hash


def test_opt_in_severity_calibration_is_captured_and_replayed(monkeypatch):
    settings = get_settings().model_copy(update={"severity_method": "global_median"})
    monkeypatch.setattr(agents, "get_settings", lambda: settings)
    assessment = SeverityJudgment(
        drop_fraction=0.10,
        provider="llama_cpp",
        reason="Supply chain sanctions could reduce revenue.",
        source="llm:unit-fixture",
        structured_response_valid=True,
        evidence_refs=["ev_01"],
    )
    monkeypatch.setattr(agents, "judge_severity", lambda *args, **kwargs: assessment)
    event, portfolio = make_inputs("Apple faces sanctions")
    service = InvestigationService()
    actor = Actor(actor_id="analyst", role=Role.ANALYST)
    record = service.run_and_store_investigation(actor, event, portfolio, evidence=EVIDENCE)

    assert record["expected_loss"] == "90.00"
    assert record["execution_manifest"]["severity_calibration"] == {
        "method": "global_median", "version": "severity-scenario-v1",
        "prior": "0.0450", "fitted_on": "splits-v1.0/tune", "applied": True,
        "raw_impact_fraction": 0.10,
    }
    assert service.replay_investigation(actor, record["investigation_id"]).exact_match

    supplied = run_investigation(event, portfolio, judgment=assessment, evidence=EVIDENCE)
    assert supplied.expected_loss == Decimal("200.00")
    assert supplied.severity_calibration["applied"] is False
