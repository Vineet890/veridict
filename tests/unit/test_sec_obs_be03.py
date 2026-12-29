"""Unit tests for BE-03 non-blocking middleware and OBS-03/04 Prometheus helpers."""

from __future__ import annotations

import inspect

from packages.core import prom_metrics
from services.api.middleware import ActorRateLimitMiddleware


def test_be_03_actor_rate_limit_offloads_session_lookup():
    src = inspect.getsource(ActorRateLimitMiddleware.__call__)
    assert "asyncio.to_thread" in src


def test_obs_03_04_metric_helpers_safe_when_disabled(monkeypatch):
    monkeypatch.setenv("VERIDICT_METRICS_ENABLED", "false")
    prom_metrics.observe_job("SUCCEEDED")
    prom_metrics.observe_ai_reason("assessed")
    prom_metrics.observe_audit_valid(True)
    prom_metrics.observe_sse_delta(1)
    prom_metrics.observe_sse_delta(-1)
