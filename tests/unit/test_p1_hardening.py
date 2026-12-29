"""Unit tests for AI-02, AI-03, AI-09, MCP-01/02, SEC-08, and SEC-13."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from packages.core.agents import detect_source_conflict
from packages.core.auth import AuthService
from packages.core.config import Settings
from packages.core.contracts import Actor, Role
from packages.core.net_security import UnsafeURLError, validate_outbound_url
from packages.core.service import InvestigationService
from packages.db.search import LEXICAL_SQL, VECTOR_SQL
from services.api.main import create_app
from services.mcp.server import actor_from_env, handle_rpc_request


def test_ai_02_scout_top_k_setting_bounds():
    assert Settings(scout_top_k=5).scout_top_k == 5
    with pytest.raises(ValueError):
        Settings(scout_top_k=0)


def test_ai_03_search_sql_enforces_publication_and_availability_as_of():
    for sql in (VECTOR_SQL, LEXICAL_SQL):
        assert "d.published_at <= %(as_of)s::timestamptz" in sql
        assert "d.ingested_at <= %(as_of)s::timestamptz" in sql


def test_ai_09_source_conflict_detects_opposing_sources():
    assert detect_source_conflict([]) is False
    assert detect_source_conflict([
        {"source_id": "s1", "content": "Material adverse supply chain disruption."},
        {"source_id": "s2", "content": "No material impact; mitigated by dual sourcing."},
    ]) is True
    # Single source discussing both sides is not a cross-source conflict.
    assert detect_source_conflict([
        {"source_id": "s1", "content": "Risk of shortfall, though offset by inventory."},
        {"source_id": "s1", "content": "Strong growth expected."},
    ]) is False


def test_mcp_01_forbids_admin_approver_and_ungated_analyst(monkeypatch):
    monkeypatch.setenv("VERIDICT_MCP_ROLE", "admin")
    with pytest.raises(PermissionError):
        actor_from_env()
    monkeypatch.setenv("VERIDICT_MCP_ROLE", "approver")
    with pytest.raises(PermissionError):
        actor_from_env()
    monkeypatch.setenv("VERIDICT_MCP_ROLE", "analyst")
    monkeypatch.delenv("VERIDICT_MCP_ALLOW_ANALYST", raising=False)
    with pytest.raises(PermissionError):
        actor_from_env()
    monkeypatch.setenv("VERIDICT_MCP_ALLOW_ANALYST", "1")
    assert actor_from_env().role == Role.ANALYST
    monkeypatch.setenv("VERIDICT_MCP_ROLE", "viewer")
    assert actor_from_env().role == Role.VIEWER


def test_mcp_02_protocol_version_negotiation():
    registry = InvestigationService().build_tool_registry()
    viewer = Actor(actor_id="v", actor_type="mcp_client", role=Role.VIEWER, tenant_id="t1")
    res = handle_rpc_request(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        registry=registry,
        actor=viewer,
    )
    assert res and res["result"]["protocolVersion"] == "2025-03-26"
    res_old = handle_rpc_request(
        {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}},
        registry=registry,
        actor=viewer,
    )
    assert res_old and res_old["result"]["protocolVersion"] == "2024-11-05"


def test_sec_08_correlation_id_sanitized():
    app = create_app(
        settings=Settings(env="test"),
        auth_service=AuthService(),
        investigation_service=InvestigationService(),
    )
    client = TestClient(app)
    r_bad = client.get("/health", headers={"X-Correlation-ID": "bad\r\ninjected header value!"})
    cid = r_bad.headers["x-correlation-id"]
    assert "injected" not in cid and "\r" not in cid and len(cid) == 36
    r_ok = client.get("/health", headers={"X-Correlation-ID": "req_123-abc.45"})
    assert r_ok.headers["x-correlation-id"] == "req_123-abc.45"


def test_sec_13_ssrf_blocks_private_metadata_and_schemes():
    for url in (
        "http://www.sec.gov/Archives/test",
        "https://169.254.169.254/latest/meta-data/",
        "https://127.0.0.1/internal",
        "https://[::ffff:127.0.0.1]/internal",
        "https://user:pass@www.sec.gov/test",
    ):
        with pytest.raises(UnsafeURLError):
            validate_outbound_url(url, allowed_hosts=["www.sec.gov", "169.254.169.254", "127.0.0.1", "[::ffff:127.0.0.1]"])
