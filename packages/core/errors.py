"""Shared domain exception types mapped to explicit HTTP status codes."""

from __future__ import annotations


class ConflictError(RuntimeError):
    """Raised when optimistic concurrency, idempotency payload, or state transitions conflict (HTTP 409)."""


class IdempotencyMismatchError(ConflictError):
    """Raised when an idempotency key is reused with a different canonical request payload."""


class InvalidTransitionError(ConflictError):
    """Raised when a workflow or approval transition violates the allowed state machine."""
