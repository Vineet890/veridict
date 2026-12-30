"""Investigation runner and RiskReport contract."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from packages.core.audit import AuditLog
from packages.core.config import DEMO_DISCLAIMER
from packages.core.contracts import PolicyVersion, WorkflowOutcome
from packages.core.entities import MAPPING_VERSION
from packages.core.events import MarketEvent
from packages.core.policy import DEFAULT_POLICY
from packages.core.portfolio import Portfolio
from packages.core.severity import SeverityJudgment


class RiskReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    headline: str
    affected_tickers: list[str]
    drop_fraction: float | None = None
    severity_source: str
    expected_loss: Decimal = Decimal("0.00")
    loss_pct_of_portfolio: Decimal = Decimal("0.0000")
    outcome: WorkflowOutcome = WorkflowOutcome.ABSTAIN
    policy_version: str = DEFAULT_POLICY.version
    policy_reasons: list[str] = Field(default_factory=list)
    policy_flags: list[str] = Field(default_factory=list)
    resolution_status: str = "RESOLVED"
    used_fixture_data: bool = True
    fallback_used: bool = False
    fallback_reason: str | None = None
    model_provider: str = "groq"
    model_id: str = "unknown"
    prompt_version: str = "severity-v1.0"
    schema_version: str = "1.0"
    request_hash: str | None = None
    response_hash: str | None = None
    cited_evidence_ids: list[str] = Field(default_factory=list)
    claim_verification: dict[str, Any] | None = None
    severity_calibration: dict[str, Any] = Field(default_factory=dict)
    structured_response_valid: bool | None = None
    llm_call_count: int = 0
    disclaimer: str = DEMO_DISCLAIMER
    evidence_provenance: list[dict[str, Any]] = Field(default_factory=list)
    price_source_label: str = "user-provided (not market data)"
    agent_report: str = ""


def _evidence_provenance(hits: list[dict]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for idx, hit in enumerate(hits, start=1):
        score = hit.get("rerank_score")
        meta = hit.get("metadata") or {}
        source_type = hit.get("source_type")
        source_label = meta.get("source")
        if not source_label:
            if source_type == "sec_10k" or str(hit.get("source_id", "")).startswith("sec:"):
                source_label = "SEC EDGAR"
            elif source_type == "news":
                source_label = "News RSS"
            elif source_type == "fixture":
                source_label = "Fixture"
            else:
                source_label = "Unknown"
        pub = hit.get("published_at") or meta.get("filed_date") or meta.get("published_at")
        pub_str = pub.isoformat() if hasattr(pub, "isoformat") else (str(pub) if pub else None)
        items.append(
            {
                "evidence_id": f"ev_{idx:02d}",
                "chunk_id": hit.get("id"),
                "chunk_index": hit.get("chunk_index"),
                "source_id": hit.get("source_id", "unknown"),
                "source": str(source_label),
                "source_type": str(source_type) if source_type else None,
                "published_at": pub_str,
                "filed_date": str(meta["filed_date"]) if meta.get("filed_date") else (pub_str[:10] if pub_str else None),
                "accession": str(meta["accession"]) if meta.get("accession") else None,
                "title": hit.get("title", "Untitled"),
                "section": hit.get("section"),
                "locator": hit.get("locator"),
                "content_hash": hit.get("content_hash"),
                "url": hit.get("url"),
                "rerank_score": round(float(score), 4) if score is not None else None,
            }
        )
    return items


def run_investigation(
    event: MarketEvent,
    portfolio: Portfolio,
    audit_log: AuditLog | None = None,
    judgment: SeverityJudgment | None = None,
    evidence: list[dict] | None = None,
    *,
    policy: PolicyVersion | None = None,
    price_snapshots: list[Any] | None = None,
    fx_snapshots: list[Any] | None = None,
    allow_fixture_prices: bool = False,
    actor_id: str = "system",
    correlation_id: str | None = None,
) -> RiskReport:
    from packages.core.agents import VERIDICT_CREW

    state_input: dict[str, Any] = {
        "event": event,
        "portfolio": portfolio,
        "affected_tickers": [],
        "evidence": evidence or [],
        "judgment": judgment,
        "policy": policy or DEFAULT_POLICY,
        "drop_fraction": None,
        "expected_loss": Decimal("0.00"),
        "loss_pct_of_portfolio": Decimal("0.0000"),
        "final_report": "",
        "step_count": 0,
        "llm_call_count": 0,
        "fx_snapshots": fx_snapshots or [],
        "allow_fixture_prices": allow_fixture_prices,
    }
    if price_snapshots is not None:
        state_input["price_snapshots"] = price_snapshots

    final_state = VERIDICT_CREW.invoke(state_input)

    resolved_judgment: SeverityJudgment | None = final_state.get("judgment")
    evaluation = final_state.get("policy_evaluation")
    resolution = final_state.get("resolution")
    calc = final_state.get("calculation")
    provenance = _evidence_provenance(final_state.get("evidence") or [])
    verification = final_state.get("claim_verification")

    used_fixture = bool(calc.used_fixture_data) if calc else portfolio.is_fixture
    if price_snapshots:
        providers = {str(getattr(s, "provider", "")).lower() for s in price_snapshots}
        if any("stooq" in p for p in providers):
            price_label = "delayed quote (Stooq)"
        elif any("fixture" in p for p in providers) or used_fixture:
            price_label = "demo fixture"
        else:
            price_label = "market data snapshot"
    else:
        price_label = "demo fixture" if used_fixture else "user-provided (not market data)"

    report = RiskReport(
        event_id=event.event_id,
        headline=event.headline,
        affected_tickers=final_state.get("affected_tickers") or [],
        drop_fraction=final_state.get("drop_fraction"),
        severity_source=resolved_judgment.source if resolved_judgment else "unknown",
        expected_loss=final_state.get("expected_loss", Decimal("0.00")),
        loss_pct_of_portfolio=final_state.get("loss_pct_of_portfolio", Decimal("0.0000")),
        outcome=evaluation.outcome if evaluation else WorkflowOutcome.ABSTAIN,
        policy_version=evaluation.policy_version if evaluation else DEFAULT_POLICY.version,
        policy_reasons=evaluation.reasons if evaluation else [],
        policy_flags=evaluation.flags if evaluation else [],
        resolution_status=resolution.status.value if resolution else "RESOLVED",
        used_fixture_data=used_fixture,
        price_source_label=price_label,
        fallback_used=bool(resolved_judgment.fallback_used) if resolved_judgment else False,
        fallback_reason=resolved_judgment.fallback_reason if resolved_judgment else None,
        model_provider=resolved_judgment.provider if resolved_judgment else "unknown",
        model_id=resolved_judgment.model if resolved_judgment else "unknown",
        prompt_version=resolved_judgment.prompt_version if resolved_judgment else "severity-v1.0",
        schema_version=resolved_judgment.schema_version if resolved_judgment else "1.0",
        request_hash=resolved_judgment.request_hash if resolved_judgment else None,
        response_hash=resolved_judgment.response_hash if resolved_judgment else None,
        cited_evidence_ids=resolved_judgment.evidence_refs if resolved_judgment else [],
        claim_verification=(
            {key: value for key, value in verification.items() if key != "claim_results"}
            if verification else None
        ),
        severity_calibration=final_state.get("severity_calibration") or {},
        structured_response_valid=resolved_judgment.structured_response_valid if resolved_judgment else None,
        llm_call_count=final_state.get("llm_call_count", 0),
        evidence_provenance=provenance,
        agent_report=final_state.get("final_report", ""),
    )

    if audit_log is not None:
        audit_log.append(
            {
                "inputs": {
                    "event": event.model_dump(mode="json"),
                    "portfolio": portfolio.model_dump(mode="json"),
                },
                "assumptions": {
                    "drop_fraction": (
                        resolved_judgment.drop_fraction if resolved_judgment else None
                    ),
                    "severity_source": (
                        resolved_judgment.source if resolved_judgment else "unknown"
                    ),
                    "severity_reason": (
                        resolved_judgment.reason if resolved_judgment else None
                    ),
                    "fallback_used": (
                        resolved_judgment.fallback_used if resolved_judgment else False
                    ),
                    "resolver": MAPPING_VERSION,
                    "retriever": "pgvector-hybrid-rrf-crossencoder-v1",
                    "policy_version": report.policy_version,
                    "policy_hash": evaluation.policy_hash if evaluation else None,
                    "evidence": provenance,
                },
                "output": report.model_dump(mode="json"),
                "agent_report": report.agent_report,
            },
            actor_id=actor_id,
            correlation_id=correlation_id,
            event_type="investigation.completed",
        )

    return report
