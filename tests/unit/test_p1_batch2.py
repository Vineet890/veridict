"""Unit tests for AI-10 revision pinning, AI-11 absolute LLM deadline, and BE-10 opaque cursor."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from packages.core import llm
from packages.core.pagination import decode_cursor, encode_cursor


def test_ai_11_expired_deadline_stops_before_http_attempt(monkeypatch):
    llm.reset_gateway_state()
    monkeypatch.setenv("GROQ_API_KEY", "test-fake-key-for-deadline-test")
    called = {"n": 0}

    def _boom_post(*args, **kwargs):
        called["n"] += 1
        raise AssertionError("HTTP request must not fire once deadline expired")

    monkeypatch.setattr(llm, "post_allowlisted_json", _boom_post)
    with pytest.raises(llm._ProviderAttemptError) as exc_info:
        llm._post_with_retries(
            provider="groq",
            model="openai/gpt-oss-20b",
            prompt="hello",
            system="",
            temperature=0.0,
            timeout_seconds=10.0,
            max_retries=2,
            max_response_bytes=65536,
            deadline=time.monotonic() - 1.0,
        )
    assert exc_info.value.trigger == "deadline_exceeded"
    assert called["n"] == 0


def test_be_10_cursor_roundtrip_and_strict_rejection():
    now = datetime.now(timezone.utc)
    uid = str(uuid4())
    token = encode_cursor(now, uid)
    ts, parsed_id = decode_cursor(token)
    assert ts == now
    assert parsed_id == uid

    for bad in ("", "not-base64!!!", encode_cursor("2026-01-01T00:00:00", uid), encode_cursor(now, "not-a-uuid")):
        with pytest.raises(ValueError):
            decode_cursor(bad)
