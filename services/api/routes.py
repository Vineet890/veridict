"""Authenticated, RBAC-enforced FastAPI routes for VERIDICT."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

import asyncio
import json as _json
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from packages.core.auth import AuthService, SessionRecord, require_role
from packages.core.config import DEMO_DISCLAIMER, Settings, is_loopback_host
from packages.core.contracts import Actor, PolicyVersion, Role
from packages.core.errors import ConflictError
from packages.core.events import MarketEvent
from packages.core.portfolio import Portfolio, Position
from packages.core.service import InvestigationService
from packages.db import notifications as notif

router = APIRouter()

SESSION_COOKIE = "veridict_session"
_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class MfaCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=6, max_length=32)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class EventSubmitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    headline: str = Field(min_length=1, max_length=500)
    asset_class: str = Field(default="Equities", min_length=1, max_length=64)
    sentiment_score: float = Field(default=0.0, ge=-1.0, le=1.0)
    source_id: str = Field(default="manual", min_length=1, max_length=128)
    timestamp: datetime | None = None


class InvestigationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    headline: str = Field(min_length=1, max_length=500)
    asset_class: str = Field(default="Equities", min_length=1, max_length=64)
    portfolio_name: str = Field(default="Portfolio", min_length=1, max_length=128)
    positions: list[Position] = Field(default_factory=list, max_length=200)
    is_fixture: bool = False
    idempotency_key: str | None = Field(default=None, max_length=128)
    policy_version: str | None = Field(default=None, max_length=64)


class NoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject", "request_more_evidence"]
    reason: str = Field(min_length=3, max_length=1000)
    idempotency_key: str = Field(min_length=1, max_length=128)
    expected_version: int | None = Field(default=None, ge=1)


class PolicyProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(min_length=1, max_length=64)
    review_drop_threshold: Decimal = Field(default=Decimal("0.20"), ge=Decimal("0"), le=Decimal("1"))
    high_drop_threshold: Decimal = Field(default=Decimal("0.50"), ge=Decimal("0"), le=Decimal("1"))
    review_loss_pct_threshold: Decimal = Field(default=Decimal("15.0"), ge=Decimal("0"), le=Decimal("100"))
    high_loss_pct_threshold: Decimal = Field(default=Decimal("30.0"), ge=Decimal("0"), le=Decimal("100"))
    separation_of_duties: bool = True
    description: str = Field(default="Custom policy version", max_length=500)
    reason: str = Field(min_length=3, max_length=500)


class PolicyDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    decision_reason: str = Field(min_length=3, max_length=500)


class ReplayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["exact", "re_evaluate"] = "exact"
    policy_version: str | None = Field(default=None, max_length=64)


class PolicyCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(min_length=1, max_length=64)
    review_drop_threshold: Decimal = Field(default=Decimal("0.20"), ge=Decimal("0"), le=Decimal("1"))
    high_drop_threshold: Decimal = Field(default=Decimal("0.50"), ge=Decimal("0"), le=Decimal("1"))
    review_loss_pct_threshold: Decimal = Field(default=Decimal("15.0"), ge=Decimal("0"), le=Decimal("100"))
    high_loss_pct_threshold: Decimal = Field(default=Decimal("30.0"), ge=Decimal("0"), le=Decimal("100"))
    separation_of_duties: bool = True
    description: str = Field(default="Custom policy version", max_length=500)


def _get_auth(request: Request) -> AuthService:
    return request.app.state.auth_service


def _get_service(request: Request) -> InvestigationService:
    return request.app.state.investigation_service


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings


def _extract_bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


def get_current_actor(request: Request) -> Actor:
    actor = _resolve_current_actor(request)
    from packages.core.structured_logging import set_log_context

    set_log_context(actor.actor_id, actor.tenant_id)
    return actor


def _resolve_current_actor(request: Request) -> Actor:
    auth = _get_auth(request)
    settings = _get_settings(request)

    bearer = _extract_bearer(request)
    if bearer:
        session: SessionRecord | None = auth.resolve_session(bearer)
        if session is None:
            raise HTTPException(status_code=401, detail="Invalid or expired token")
        return session.actor

    cookie_token = request.cookies.get(SESSION_COOKIE)
    if cookie_token:
        session = auth.resolve_session(cookie_token)
        if session is None:
            raise HTTPException(status_code=401, detail="Invalid or expired session")
        if request.method in _MUTATING_METHODS:
            csrf = request.headers.get("x-csrf-token")
            if not auth.verify_csrf(session, csrf):
                raise HTTPException(status_code=403, detail="Invalid CSRF token")
        return session.actor

    # Opt-in loopback-only bypass — strictly impossible in production.
    if settings.auth_disabled_loopback_dev and settings.env == "development":
        client_host = request.client.host if request.client else ""
        if is_loopback_host(client_host):
            return Actor(
                actor_id="dev-loopback",
                actor_type="user",
                role=Role.ADMIN,
                tenant_id="default",
                username="dev-loopback",
            )

    raise HTTPException(status_code=401, detail="Authentication required")


@router.post("/auth/login")
def login(payload: LoginRequest, request: Request, response: Response) -> dict:
    auth = _get_auth(request)
    settings = _get_settings(request)
    service = _get_service(request)

    result = auth.authenticate(payload.username, payload.password)
    if result is None:
        service.audit_log.append(
            {"username": payload.username[:64], "reason": "invalid_credentials"},
            actor_type="user",
            actor_id="anonymous",
            event_type="auth.login_failed",
        )
        raise HTTPException(status_code=401, detail="Invalid credentials")

    # Session fixation defense: revoke any pre-existing cookie session on fresh login.
    prior_cookie = request.cookies.get(SESSION_COOKIE)
    if prior_cookie:
        auth.revoke_session(prior_cookie)

    raw_token, session = result
    response.set_cookie(
        key=SESSION_COOKIE,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=(settings.env == "production"),
        max_age=settings.session_ttl_seconds,
    )
    # Browser clients authenticate solely via the HttpOnly cookie + CSRF token
    # so session tokens are never exposed to JavaScript.
    if request.headers.get("x-client-type", "").strip().lower() == "browser":
        return {
            "token_type": "cookie",  # nosec B105 -- auth mode label, not a credential
            "csrf_token": session.csrf_token,
            "actor": session.actor.model_dump(mode="json"),
            "disclaimer": DEMO_DISCLAIMER,
        }
    return {
        "access_token": raw_token,
        "token_type": "bearer",  # nosec B105 -- RFC 6750 literal, not a credential
        "csrf_token": session.csrf_token,
        "actor": session.actor.model_dump(mode="json"),
        "disclaimer": DEMO_DISCLAIMER,
    }


@router.post("/auth/logout")
def logout(request: Request, response: Response) -> dict:
    auth = _get_auth(request)
    bearer = _extract_bearer(request)
    cookie_token = request.cookies.get(SESSION_COOKIE)
    if bearer:
        auth.revoke_session(bearer)
    elif cookie_token:
        session = auth.resolve_session(cookie_token)
        if session is not None:
            csrf = request.headers.get("x-csrf-token")
            if not auth.verify_csrf(session, csrf):
                raise HTTPException(status_code=403, detail="Invalid CSRF token")
            auth.revoke_session(cookie_token)
    response.delete_cookie(SESSION_COOKIE)
    return {"status": "logged_out"}


@router.get("/auth/me")
def me(actor: Actor = Depends(get_current_actor)) -> dict:
    return {"actor": actor.model_dump(mode="json"), "disclaimer": DEMO_DISCLAIMER}


def _session_token_hash(request: Request) -> str | None:
    auth = _get_auth(request)
    raw = _extract_bearer(request) or request.cookies.get(SESSION_COOKIE)
    return auth._hash_token(raw) if raw else None  # noqa: SLF001


def _get_mfa(request: Request):
    return request.app.state.mfa_manager


@router.get("/auth/mfa/status")
def mfa_status(request: Request, actor: Actor = Depends(get_current_actor)) -> dict:
    return _get_mfa(request).status(actor.actor_id)


@router.post("/auth/mfa/enroll")
def mfa_enroll(request: Request, actor: Actor = Depends(get_current_actor)) -> dict:
    service = _get_service(request)
    try:
        res = _get_mfa(request).enroll(actor.actor_id, actor.username or actor.actor_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    service.audit_log.append(
        {"user_id": actor.actor_id, "action": "mfa_enroll_started"},
        actor_type="user",
        actor_id=actor.actor_id,
        event_type="auth.mfa_enrolled",
    )
    return res


@router.post("/auth/mfa/confirm")
def mfa_confirm(
    payload: MfaCodeRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    from packages.core.enterprise_iam import IdentityError

    service = _get_service(request)
    try:
        res = _get_mfa(request).confirm(
            actor.actor_id,
            payload.code,
            session_token_hash=_session_token_hash(request),
        )
    except IdentityError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    service.audit_log.append(
        {"user_id": actor.actor_id, "method": res["method"]},
        actor_type="user",
        actor_id=actor.actor_id,
        event_type="auth.mfa_confirmed",
    )
    return res


@router.post("/auth/mfa/verify")
def mfa_verify(
    payload: MfaCodeRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    from packages.core.enterprise_iam import IdentityError

    service = _get_service(request)
    try:
        res = _get_mfa(request).verify(
            actor.actor_id,
            payload.code,
            session_token_hash=_session_token_hash(request),
        )
    except IdentityError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    service.audit_log.append(
        {"user_id": actor.actor_id, "method": res["method"]},
        actor_type="user",
        actor_id=actor.actor_id,
        event_type="auth.mfa_verified",
    )
    return res


@router.post("/auth/mfa/disable")
def mfa_disable(
    payload: MfaCodeRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    from packages.core.enterprise_iam import IdentityError

    service = _get_service(request)
    try:
        res = _get_mfa(request).disable(actor.actor_id, payload.code)
    except IdentityError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    service.audit_log.append(
        {"user_id": actor.actor_id, "sessions_revoked": True},
        actor_type="user",
        actor_id=actor.actor_id,
        event_type="auth.mfa_disabled",
    )
    return res


@router.post("/events")
def submit_event(
    payload: EventSubmitRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        require_role(actor, Role.ANALYST)
        event = MarketEvent(
            headline=payload.headline,
            timestamp=payload.timestamp or datetime.now(timezone.utc),
            asset_class=payload.asset_class,
            sentiment_score=payload.sentiment_score,
            source_id=payload.source_id,
        )
        stored, created = service.submit_event(actor, event)
        return {
            "event": stored.model_dump(mode="json"),
            "created": created,
            "disclaimer": DEMO_DISCLAIMER,
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/investigations")
def create_investigation(
    payload: InvestigationRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        require_role(actor, Role.ANALYST)
        event = MarketEvent(
            headline=payload.headline,
            timestamp=datetime.now(timezone.utc),
            asset_class=payload.asset_class,
            sentiment_score=0.0,
        )
        portfolio = Portfolio(
            name=payload.portfolio_name,
            positions=payload.positions,
            is_fixture=payload.is_fixture,
        )
        idem_key = payload.idempotency_key or request.headers.get("idempotency-key")
        # P0-11: Server assigns price/data provenance classification; client cannot claim verified market data.
        server_origin = "synthetic_demo" if payload.is_fixture else "manual_unverified"
        record = service.run_and_store_investigation(
            actor,
            event,
            portfolio,
            idempotency_key=idem_key,
            policy_version=payload.policy_version,
            correlation_id=getattr(request.state, "correlation_id", None),
        )
        # Include top-level report fields for API compatibility.
        return {
            **record["report"],
            "investigation_id": record["investigation_id"],
            "status": record["status"],
            "version": record.get("version", 1),
            "server_data_classification": server_origin,
        }
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/investigations")
def list_investigations(
    request: Request,
    offset: int = Query(default=0, ge=0, le=10000),
    limit: int = Query(default=50, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=256),
    actor: Actor = Depends(get_current_actor),
) -> dict:
    from packages.core.pagination import decode_cursor, encode_cursor

    service = _get_service(request)
    try:
        before_cursor = decode_cursor(cursor) if cursor else None
        items = service.list_investigations(
            actor,
            offset=offset,
            limit=limit,
            before_cursor=before_cursor,
        )
        next_cursor = (
            encode_cursor(items[-1]["created_at"], items[-1]["investigation_id"])
            if len(items) == limit and items[-1].get("created_at") and items[-1].get("investigation_id")
            else None
        )
        return {
            "items": items,
            "count": len(items),
            "next_cursor": next_cursor,
            "disclaimer": DEMO_DISCLAIMER,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@router.get("/investigations/{investigation_id}")
def get_investigation(
    investigation_id: str,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        return service.get_investigation(actor, investigation_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/investigations/{investigation_id}/trace")
def get_investigation_trace(
    investigation_id: str,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        return service.get_trace(actor, investigation_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/investigations/{investigation_id}/evidence")
def get_investigation_evidence(
    investigation_id: str,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        rec = service.get_investigation(actor, investigation_id)
        return {
            "investigation_id": investigation_id,
            "evidence": rec.get("evidence", []),
            "disclaimer": DEMO_DISCLAIMER,
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/investigations/{investigation_id}/notes")
def add_note(
    investigation_id: str,
    payload: NoteRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        return service.add_note(actor, investigation_id, payload.text)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/investigations/{investigation_id}/approvals")
def create_approval(
    investigation_id: str,
    payload: ApprovalRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    from packages.core.enterprise_iam import IdentityError

    service = _get_service(request)
    try:
        require_role(actor, Role.APPROVER)
        _get_mfa(request).require_step_up_if_enabled(
            actor.actor_id, _session_token_hash(request), role=actor.role.value
        )
        action = service.record_approval(
            actor,
            investigation_id,
            decision=payload.decision,
            reason=payload.reason,
            idempotency_key=payload.idempotency_key,
            expected_version=payload.expected_version,
        )
        return action.model_dump(mode="json")
    except IdentityError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/investigations/{investigation_id}/replay")
def replay_decision(
    investigation_id: str,
    payload: ReplayRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        run = service.replay_investigation(
            actor,
            investigation_id,
            mode=payload.mode,
            policy_version=payload.policy_version,
        )
        return run.model_dump(mode="json")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/evidence/search")
def search_evidence(
    query: str = Query(min_length=1, max_length=300),
    ticker: str | None = Query(default=None, max_length=16),
    top_k: int = Query(default=3, ge=1, le=10),
    actor: Actor = Depends(get_current_actor),
) -> dict:
    try:
        require_role(actor, Role.VIEWER)
        from packages.core.retrieve import retrieve_evidence

        hits, _, citations = retrieve_evidence(query, ticker=ticker, top_k=top_k)
        return {
            "query": query,
            "results": [
                {
                    "evidence_id": c.evidence_id,
                    "chunk_id": c.chunk_id,
                    "source_id": c.source_id,
                    "title": c.title,
                    "section": c.section,
                    "locator": c.locator,
                    "content_hash": c.content_hash,
                    "url": c.url,
                    "content": hit["content"],
                    "rerank_score": hit.get("rerank_score"),
                }
                for hit, c in zip(hits, citations)
            ],
            "disclaimer": DEMO_DISCLAIMER,
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except (OSError, RuntimeError, ValueError, TimeoutError):
        raise HTTPException(status_code=503, detail="Evidence retrieval unavailable")


@router.get("/audit/verify")
def verify_audit(
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        return service.verify_audit(actor).model_dump(mode="json")
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@router.post("/audit/checkpoints/sign")
def sign_audit_checkpoint(
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    """P0-07 local: sign current verified audit chain head with local Ed25519 keyring."""
    import os
    from pathlib import Path

    from packages.core.enterprise_iam import IdentityError
    from packages.core.local_ed25519 import LocalFileEd25519Provider

    service = _get_service(request)
    try:
        require_role(actor, Role.ADMIN)
        _get_mfa(request).require_step_up_if_enabled(
            actor.actor_id, _session_token_hash(request), role=actor.role.value
        )
        verdict = service.verify_audit(actor)
        if not verdict.valid:
            raise HTTPException(
                status_code=409,
                detail=f"Refusing to sign invalid audit chain (failing sequence: {verdict.first_failing_sequence})",
            )
        key_dir = Path(os.getenv("VERIDICT_KEY_DIR", ".veridict_keys"))
        provider = LocalFileEd25519Provider(key_dir)
        seq = int(verdict.head_sequence or verdict.record_count or 0)
        head_hash = str(verdict.head_hash or ("0" * 64))
        cp = provider.sign_checkpoint(sequence=seq, record_hash=head_hash)
        return {**cp, "chain_valid": True}
    except IdentityError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/audit/keys/rotate")
def rotate_audit_signing_key(
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    """P0-07 local: rotate local Ed25519 audit signing key (ADMIN + MFA step-up)."""
    import os
    import secrets
    from pathlib import Path

    from packages.core.enterprise_iam import IdentityError
    from packages.core.local_ed25519 import LocalFileEd25519Provider

    try:
        require_role(actor, Role.ADMIN)
        _get_mfa(request).require_step_up_if_enabled(
            actor.actor_id, _session_token_hash(request), role=actor.role.value
        )
        key_dir = Path(os.getenv("VERIDICT_KEY_DIR", ".veridict_keys"))
        provider = LocalFileEd25519Provider(key_dir)
        new_id = f"local-ed25519-{secrets.token_hex(4)}"
        return provider.rotate_key(new_id)
    except IdentityError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/audit/events")
def list_audit_events(
    request: Request,
    offset: int = Query(default=0, ge=0, le=10000),
    limit: int = Query(default=50, ge=1, le=200),
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        # Full raw audit payloads may span tenants; restrict to ADMIN.
        require_role(actor, Role.ADMIN)
        records = service.audit_log.list_records(offset=offset, limit=limit)
        return {
            "items": [r.model_dump(mode="json") for r in records],
            "count": len(records),
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@router.get("/audit/events/tenant")
def list_tenant_audit_events(
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    actor: Actor = Depends(get_current_actor),
) -> dict:
    """SEC-09: Tenant-scoped audit metadata view (excludes cross-tenant records and raw payloads)."""
    service = _get_service(request)
    try:
        require_role(actor, Role.APPROVER)
        visible_ids = {
            r["investigation_id"] for r in service.list_investigations(actor, limit=100)
        }
        records = service.audit_log.list_records(offset=0, limit=500)
        scoped = [
            {
                "sequence_number": r.sequence,
                "event_id": r.event_id,
                "occurred_at": r.occurred_at.isoformat() if hasattr(r.occurred_at, "isoformat") else str(r.occurred_at),
                "event_type": r.event_type,
                "actor_id": r.actor_id,
                "investigation_id": r.investigation_id,
                "event_hash": r.record_hash,
            }
            for r in records
            if r.investigation_id in visible_ids
        ][:limit]
        return {"tenant_id": actor.tenant_id, "items": scoped, "count": len(scoped)}
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@router.get("/policies")
def list_policies(
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        return {
            "items": [p.model_dump(mode="json") for p in service.list_policies(actor)],
            "active_version": service.active_policy.version,
        }
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@router.post("/policies")
def create_policy(
    payload: PolicyCreateRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    from packages.core.enterprise_iam import IdentityError

    try:
        require_role(actor, Role.ADMIN)
        _get_mfa(request).require_step_up_if_enabled(
            actor.actor_id, _session_token_hash(request), role=actor.role.value
        )
        policy = PolicyVersion(
            version=payload.version,
            author=actor.actor_id,
            review_drop_threshold=payload.review_drop_threshold,
            high_drop_threshold=payload.high_drop_threshold,
            review_loss_pct_threshold=payload.review_loss_pct_threshold,
            high_loss_pct_threshold=payload.high_loss_pct_threshold,
            separation_of_duties=payload.separation_of_duties,
            description=payload.description,
        )
        saved = service.register_policy(actor, policy)
        return saved.model_dump(mode="json")
    except IdentityError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/policies/proposals", status_code=201)
def propose_policy(
    payload: PolicyProposalRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        policy = PolicyVersion(
            version=payload.version,
            author=actor.actor_id,
            review_drop_threshold=payload.review_drop_threshold,
            high_drop_threshold=payload.high_drop_threshold,
            review_loss_pct_threshold=payload.review_loss_pct_threshold,
            high_loss_pct_threshold=payload.high_loss_pct_threshold,
            separation_of_duties=payload.separation_of_duties,
            description=payload.description,
        )
        return service.propose_policy_change(actor, policy, reason=payload.reason)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/policies/proposals/{request_id}/decision")
def decide_policy_proposal(
    request_id: str,
    payload: PolicyDecisionRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    from packages.core.enterprise_iam import IdentityError

    try:
        _get_mfa(request).require_step_up_if_enabled(
            actor.actor_id, _session_token_hash(request), role=actor.role.value
        )
        return service.approve_policy_change(
            actor,
            request_id,
            decision=payload.decision,
            decision_reason=payload.decision_reason,
        )
    except IdentityError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/investigations/jobs", status_code=202)
def submit_investigation_job(
    payload: InvestigationRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        require_role(actor, Role.ANALYST)
        event = MarketEvent(
            headline=payload.headline,
            timestamp=datetime.now(timezone.utc),
            asset_class=payload.asset_class,
            sentiment_score=0.0,
        )
        portfolio = Portfolio(
            name=payload.portfolio_name,
            positions=payload.positions,
            is_fixture=payload.is_fixture,
        )
        dedupe_key = (
            payload.idempotency_key
            or request.headers.get("idempotency-key")
            or event.idempotency_key
        )
        corr_id = getattr(request.state, "correlation_id", None)
        job = service.jobs.submit(
            actor,
            idempotency_key=dedupe_key,
            request_payload=payload.model_dump(mode="json"),
            runner=lambda: service.run_and_store_investigation(
                actor,
                event,
                portfolio,
                idempotency_key=dedupe_key,
                policy_version=payload.policy_version,
                correlation_id=corr_id,
            ),
        )
        return {
            "job_id": job["job_id"],
            "status": job["status"],
            "result_investigation_id": job.get("result_investigation_id"),
            "disclaimer": DEMO_DISCLAIMER,
        }
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/investigations/jobs/{job_id}")
def get_investigation_job(
    job_id: str,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        return service.jobs.get(actor, job_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/investigations/jobs/{job_id}/cancel")
def cancel_investigation_job(
    job_id: str,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    try:
        return service.jobs.cancel(actor, job_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/system/metrics")
def system_metrics(
    actor: Actor = Depends(get_current_actor),
) -> dict:
    from packages.core.metrics import METRICS

    try:
        require_role(actor, Role.ADMIN)
        return METRICS.snapshot()
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


@router.get("/system/costs")
def system_costs(
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    service = _get_service(request)
    return service.get_cost_summary(actor)


@router.get("/system/capabilities")
def system_capabilities(
    actor: Actor = Depends(get_current_actor),
) -> dict:
    from packages.core.profiles import get_capabilities

    require_role(actor, Role.VIEWER)
    return get_capabilities()


@router.get("/system/status")
def system_status(
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    from packages.core import embeddings, reranker

    service = _get_service(request)
    settings = _get_settings(request)
    require_role(actor, Role.VIEWER)
    return {
        "service": "veridict",
        "version": "0.2.0",
        "env": settings.env,
        "active_policy_version": service.active_policy.version,
        "embedding_model_loaded": embeddings.is_loaded(),
        "reranker_model_loaded": reranker.is_loaded(),
        "audit_note": "Tamper-evident SHA-256 hash chain (external checkpoints recommended).",
        "disclaimer": DEMO_DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# Notifications (0008): WORM event log, SSE stream, read state, watchlist.
# Cookie-only auth on SSE — tokens never appear in URLs/logs.
# ---------------------------------------------------------------------------

_log = logging.getLogger("veridict.notifications")


def _notif_actor(request: Request) -> Actor:
    """SSE/polling auth: session cookie only, never a URL token."""
    cookie = request.cookies.get(SESSION_COOKIE)
    if not cookie:
        raise HTTPException(status_code=401, detail="Session cookie required")
    auth: AuthService = _get_auth(request)
    session = auth.resolve_session(cookie)
    if session is None:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    from packages.core.structured_logging import set_log_context

    set_log_context(session.actor.actor_id, session.actor.tenant_id)
    return session.actor


def _parse_cursor(raw: str | None) -> tuple[str, str] | None:
    if not raw or "|" not in raw:
        return None
    ts, _, eid = raw.partition("|")
    return (ts, eid) if ts and eid else None


def _cursor_of(ev: dict) -> str:
    return f"{ev['created_at']}|{ev['event_id']}"


@router.get("/events")
def list_events(
    request: Request,
    since: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    actor: Actor = Depends(get_current_actor),
) -> dict:
    items = notif.list_notifications(actor, since=_parse_cursor(since), limit=limit)
    return {"items": items, "next_cursor": _cursor_of(items[-1]) if items else None}


@router.get("/events/unread-count")
def events_unread_count(
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    return {"unread": notif.unread_count(actor)}


@router.post("/events/{event_id}/read", status_code=204)
def mark_event_read(
    event_id: str,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> Response:
    notif.mark_read(actor, event_id)
    return Response(status_code=204)


@router.post("/events/read-all")
def mark_all_events_read(
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    return {"marked": notif.mark_all_read(actor)}


@router.delete("/events/read-state", status_code=204)
def dismiss_events(
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> Response:
    notif.dismiss(actor)
    return Response(status_code=204)


@router.get("/events/stream")
async def events_stream(
    request: Request,
    since: str | None = Query(default=None),
) -> StreamingResponse:
    actor = _notif_actor(request)
    auth = _get_auth(request)
    settings = _get_settings(request)
    bearer = _extract_bearer(request)
    cookie_token = request.cookies.get(SESSION_COOKIE)
    session_token = bearer or cookie_token
    allow_loopback_bypass = bool(
        not session_token
        and settings.auth_disabled_loopback_dev
        and settings.env == "development"
    )
    max_stream_seconds = int(getattr(settings, "sse_max_stream_seconds", 900))
    cursor = _parse_cursor(
        request.headers.get("last-event-id") or since
    )

    async def gen():
        nonlocal cursor, actor
        idle = 0
        started = asyncio.get_running_loop().time()
        try:
            while True:
                if await request.is_disconnected():
                    return
                if asyncio.get_running_loop().time() - started >= max_stream_seconds:
                    yield "event: stream_expired\ndata: {\"reason\":\"max_lifetime\"}\n\n"
                    return
                # P0-08: Revalidate session revocation, account active status, and role/tenant each tick.
                if not allow_loopback_bypass:
                    session = await asyncio.to_thread(auth.resolve_session, session_token)
                    if session is None:
                        yield "event: session_expired\ndata: {\"reason\":\"revoked_or_expired\"}\n\n"
                        return
                    actor = session.actor
                try:
                    items = await asyncio.to_thread(
                        notif.list_notifications, actor,
                        since=cursor, limit=100,
                    )
                except Exception:  # noqa: BLE001 -- fail-open delivery
                    _log.warning("notification poll failed", exc_info=True)
                    items = []
                for ev in items:
                    cursor = (_cursor_of(ev).split("|", 1)[0], ev["event_id"])
                    # stable composite cursor: created_at|event_id
                    yield (
                        f"id: {_cursor_of(ev)}\n"
                        f"event: notification\n"
                        f"data: {_json.dumps(ev, default=str)}\n\n"
                    )
                    idle = 0
                if not items:
                    idle += 1
                    if idle % 5 == 0:
                        yield ": heartbeat\n\n"
                await asyncio.sleep(2.0)
        except Exception:  # noqa: BLE001 -- fail-open delivery boundary
            # Delivery failure never affects investigations.
            _log.warning("notification stream ended", exc_info=True)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


class WatchlistRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issuer_ticker: str = Field(min_length=1, max_length=32)


@router.get("/watchlist")
def get_watchlist(
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    return {"items": notif.list_watchlist(actor)}


@router.post("/watchlist", status_code=201)
def add_watchlist(
    payload: WatchlistRequest,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    try:
        return notif.add_watchlist(actor, payload.issuer_ticker)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.delete("/watchlist/{watch_id}", status_code=204)
def remove_watchlist(
    watch_id: str,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> Response:
    if not notif.remove_watchlist(actor, watch_id):
        raise HTTPException(status_code=404, detail="Watchlist entry not found")
    return Response(status_code=204)


@router.get("/filings/{ticker}")
def issuer_filings(
    ticker: str,
    request: Request,
    actor: Actor = Depends(get_current_actor),
) -> dict:
    """Real cached EDGAR filings for an issuer dossier (metadata ticker match)."""
    from packages.db.connection import pooled_connection

    t = ticker.strip().upper()
    with pooled_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT d.source_id, d.title, d.url, d.published_at, d.ingested_at, d.metadata,
                   COUNT(c.id) AS chunk_count,
                   MIN(c.embedding_model) AS embedding_model
            FROM documents d
            LEFT JOIN chunks c ON c.document_id = d.id
            WHERE d.source_type = 'sec_10k'
              AND upper(d.metadata->>'ticker') = %s
            GROUP BY d.id
            ORDER BY d.published_at DESC NULLS LAST
            LIMIT 20
            """,
            (t,),
        )
        rows = cur.fetchall()
    return {
        "issuer": t,
        "filings": [
            {
                "source_id": r[0], "title": r[1], "url": r[2],
                "published_at": r[3].isoformat() if r[3] else None,
                "ingested_at": r[4].isoformat() if r[4] else None,
                "accession": (r[5] or {}).get("accession"),
                "form": (r[5] or {}).get("form"),
                "content_hash": (r[5] or {}).get("content_hash"),
                "extraction_version": (r[5] or {}).get("extraction_version"),
                "chunk_count": int(r[6] or 0),
                "embedding_model": r[7],
            }
            for r in rows
        ],
    }
