"""Integration test for SEC-01 Redis atomic distributed rate-limit counter."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from packages.core.auth import AuthService
from packages.core.config import Settings
from packages.core.service import InvestigationService
from packages.db.redis_cache import cache
from services.api.main import create_app


@pytest.mark.integration
def test_sec_01_redis_atomic_rate_limit_enforced_and_ttl_bounded(monkeypatch):
    if not cache.available():
        pytest.skip("Redis unavailable")
    key = cache.cache_key("rl-test", uuid.uuid4().hex[:8])
    c1, ttl1 = cache.incr_with_ttl(key, 10)
    c2, ttl2 = cache.incr_with_ttl(key, 10)
    assert (c1, c2) == (1, 2)
    assert 1 <= ttl1 <= 10 and 1 <= ttl2 <= 10
    cache.delete(key)

    client_key = cache.cache_key("rl", "ip:testclient")
    cache.delete(client_key)
    try:
        monkeypatch.setenv("VERIDICT_REDIS_RATE_LIMIT", "true")
        app = create_app(
            settings=Settings(env="test", rate_limit_rpm=2, rate_limit_per_min=100, rate_limit_window_seconds=30),
            auth_service=AuthService(),
            investigation_service=InvestigationService(),
        )
        client = TestClient(app)
        codes = [client.get("/ready").status_code for _ in range(3)]
        assert codes == [200, 200, 429]
    finally:
        cache.delete(client_key)
