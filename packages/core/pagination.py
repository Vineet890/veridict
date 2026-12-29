"""Opaque keyset pagination cursor encoder/decoder (BE-10)."""

from __future__ import annotations

import base64
import json
from datetime import datetime
from uuid import UUID

_MAX_CURSOR_CHARS = 256


def encode_cursor(created_at: datetime | str, record_id: str) -> str:
    """Encode a (created_at ISO timestamp, UUID/id) pair into a URL-safe opaque token."""
    ts = created_at.isoformat() if isinstance(created_at, datetime) else str(created_at)
    raw = json.dumps({"t": ts, "id": str(record_id)}, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(token: str) -> tuple[datetime, str]:
    """Decode and strictly validate an opaque cursor token (rejects malformed input with ValueError)."""
    if not token or len(token) > _MAX_CURSOR_CHARS:
        raise ValueError("Invalid pagination cursor")
    padded = token + "=" * ((4 - len(token) % 4) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("Malformed pagination cursor") from exc
    if not isinstance(data, dict) or set(data.keys()) != {"t", "id"}:
        raise ValueError("Invalid cursor structure")
    try:
        ts = datetime.fromisoformat(str(data["t"]).replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Invalid cursor timestamp") from exc
    if ts.tzinfo is None:
        raise ValueError("Cursor timestamp must include timezone")
    raw_id = str(data["id"])
    try:
        UUID(raw_id)
    except ValueError as exc:
        raise ValueError("Invalid cursor record id") from exc
    return ts, raw_id
