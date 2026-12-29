"""Local-first TOTP MFA persistence & verification (P0-10 / SEC-04).

Reuses RFC 6238 `TotpMfaService` from `packages.core.enterprise_iam` and adds:
- PostgreSQL persistence in `user_mfa` (migration 0014) when available.
- SHA-256 hashed single-use recovery codes (never stored in plaintext).
- Persistent `last_used_step` replay guard across restarts.
- Persistent failed-attempt lockout (`MAX_MFA_FAILURES = 5`, `LOCKOUT_SECONDS = 300`).
- Session assurance updates (`auth_sessions.mfa_verified_at`, `auth_methods`).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

from packages.core.enterprise_iam import IdentityError, TotpMfaService

MAX_MFA_FAILURES = 5
LOCKOUT_SECONDS = 300
RECOVERY_CODE_COUNT = 8


def _hash_recovery_code(code: str) -> str:
    normalized = code.strip().upper().replace("-", "")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _generate_recovery_codes(count: int = RECOVERY_CODE_COUNT) -> tuple[list[str], list[str]]:
    raw_codes: list[str] = []
    hashes: list[str] = []
    for _ in range(count):
        token = secrets.token_hex(5).upper()
        formatted = f"{token[:5]}-{token[5:]}"
        raw_codes.append(formatted)
        hashes.append(_hash_recovery_code(formatted))
    return raw_codes, hashes


def _provisioning_uri(secret_b32: str, username: str, issuer: str = "VERIDICT") -> str:
    label = quote(f"{issuer}:{username}")
    return f"otpauth://totp/{label}?secret={secret_b32}&issuer={quote(issuer)}&period=30&digits=6"


def _match_totp_step(
    totp: TotpMfaService,
    secret_b32: str,
    code: str,
    *,
    last_used_step: int | None,
    now_ts: float | None = None,
    skew_steps: int = 1,
) -> int | None:
    clean = code.strip()
    if len(clean) != 6 or not clean.isdigit():
        return None
    step_now = int((now_ts if now_ts is not None else time.time()) // 30)
    for delta in range(-skew_steps, skew_steps + 1):
        step = step_now + delta
        expected = totp._code_at_step(secret_b32, step)  # noqa: SLF001
        if hmac.compare_digest(expected, clean):
            if last_used_step is not None and step <= last_used_step:
                return None  # Replay blocked (persisted across restarts).
            return step
    return None


class LocalMfaManager:
    """Thread-safe local TOTP MFA manager supporting Postgres and in-memory modes."""

    def __init__(self, *, use_postgres: bool) -> None:
        self._use_postgres = use_postgres
        self._totp = TotpMfaService()
        self._lock = threading.Lock()
        self._mem_records: dict[str, dict[str, Any]] = {}
        self._mem_sessions: dict[str, dict[str, Any]] = {}

    def status(self, user_id: str) -> dict[str, Any]:
        if self._use_postgres:
            from packages.db.connection import pooled_connection

            with pooled_connection() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT enabled, recovery_hashes_json, locked_until, confirmed_at
                    FROM user_mfa WHERE user_id = %s
                    """,
                    (user_id,),
                )
                row = cur.fetchone()
            if not row:
                return {"enrolled": False, "enabled": False, "recovery_codes_remaining": 0}
            return {
                "enrolled": True,
                "enabled": bool(row[0]),
                "recovery_codes_remaining": len(row[1] or []),
                "locked_until": row[2].isoformat() if row[2] else None,
                "confirmed_at": row[3].isoformat() if row[3] else None,
            }
        with self._lock:
            rec = self._mem_records.get(user_id)
            if not rec:
                return {"enrolled": False, "enabled": False, "recovery_codes_remaining": 0}
            locked_until = rec.get("locked_until")
            return {
                "enrolled": True,
                "enabled": bool(rec["enabled"]),
                "recovery_codes_remaining": len(rec["recovery_hashes"]),
                "locked_until": locked_until.isoformat() if locked_until else None,
                "confirmed_at": rec["confirmed_at"].isoformat() if rec.get("confirmed_at") else None,
            }

    def enroll(self, user_id: str, username: str) -> dict[str, Any]:
        secret_b32 = self._totp.generate_secret()
        recovery_codes, recovery_hashes = _generate_recovery_codes()
        now = datetime.now(timezone.utc)
        if self._use_postgres:
            from packages.db.connection import pooled_connection

            with pooled_connection() as conn:
                with conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            "SELECT enabled FROM user_mfa WHERE user_id = %s FOR UPDATE",
                            (user_id,),
                        )
                        existing = cur.fetchone()
                        if existing and existing[0]:
                            raise ValueError("MFA is already enabled for this account")
                        cur.execute(
                            """
                            INSERT INTO user_mfa (
                                user_id, secret_b32, enabled, recovery_hashes_json,
                                failed_attempts, locked_until, last_used_step, enrolled_at, confirmed_at
                            ) VALUES (%s, %s, FALSE, %s::jsonb, 0, NULL, NULL, %s, NULL)
                            ON CONFLICT (user_id) DO UPDATE SET
                                secret_b32 = EXCLUDED.secret_b32,
                                enabled = FALSE,
                                recovery_hashes_json = EXCLUDED.recovery_hashes_json,
                                failed_attempts = 0,
                                locked_until = NULL,
                                last_used_step = NULL,
                                enrolled_at = EXCLUDED.enrolled_at,
                                confirmed_at = NULL
                            """,
                            (user_id, secret_b32, json.dumps(recovery_hashes), now),
                        )
        else:
            with self._lock:
                existing_mem = self._mem_records.get(user_id)
                if existing_mem and existing_mem["enabled"]:
                    raise ValueError("MFA is already enabled for this account")
                self._mem_records[user_id] = {
                    "secret_b32": secret_b32,
                    "enabled": False,
                    "recovery_hashes": list(recovery_hashes),
                    "failed_attempts": 0,
                    "locked_until": None,
                    "last_used_step": None,
                    "enrolled_at": now,
                    "confirmed_at": None,
                }
        return {
            "secret_b32": secret_b32,
            "otpauth_uri": _provisioning_uri(secret_b32, username),
            "recovery_codes": recovery_codes,
            "note": "Store recovery codes safely now; only SHA-256 digests are persisted.",
        }

    def confirm(
        self,
        user_id: str,
        code: str,
        *,
        session_token_hash: str | None = None,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        return self._verify_or_confirm(
            user_id,
            code,
            confirm_mode=True,
            session_token_hash=session_token_hash,
            now_ts=now_ts,
        )

    def verify(
        self,
        user_id: str,
        code: str,
        *,
        session_token_hash: str | None = None,
        now_ts: float | None = None,
    ) -> dict[str, Any]:
        return self._verify_or_confirm(
            user_id,
            code,
            confirm_mode=False,
            session_token_hash=session_token_hash,
            now_ts=now_ts,
        )

    def _verify_or_confirm(
        self,
        user_id: str,
        code: str,
        *,
        confirm_mode: bool,
        session_token_hash: str | None,
        now_ts: float | None,
    ) -> dict[str, Any]:
        now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc) if now_ts is not None else datetime.now(timezone.utc)
        if self._use_postgres:
            return self._verify_postgres(
                user_id,
                code,
                confirm_mode=confirm_mode,
                session_token_hash=session_token_hash,
                now_dt=now_dt,
                now_ts=now_ts,
            )
        return self._verify_memory(
            user_id,
            code,
            confirm_mode=confirm_mode,
            session_token_hash=session_token_hash,
            now_dt=now_dt,
            now_ts=now_ts,
        )

    def _verify_postgres(
        self,
        user_id: str,
        code: str,
        *,
        confirm_mode: bool,
        session_token_hash: str | None,
        now_dt: datetime,
        now_ts: float | None,
    ) -> dict[str, Any]:
        from packages.db.connection import pooled_connection

        err: IdentityError | None = None
        result: dict[str, Any] | None = None

        with pooled_connection() as conn:
            with conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT secret_b32, enabled, recovery_hashes_json,
                               failed_attempts, locked_until, last_used_step
                        FROM user_mfa WHERE user_id = %s FOR UPDATE
                        """,
                        (user_id,),
                    )
                    row = cur.fetchone()
                    if not row:
                        raise IdentityError("MFA is not enrolled for this user")
                    secret_b32, enabled, rec_hashes_raw, failed, locked_until, last_step = row
                    rec_hashes = list(rec_hashes_raw or [])
                    if not confirm_mode and not enabled:
                        raise IdentityError("MFA enrollment is not yet confirmed")
                    if locked_until is not None and now_dt < locked_until:
                        raise IdentityError("MFA temporarily locked due to repeated failures")

                    matched_step = _match_totp_step(
                        self._totp,
                        secret_b32,
                        code,
                        last_used_step=last_step,
                        now_ts=now_ts,
                    )
                    used_recovery = False
                    if matched_step is None and not confirm_mode:
                        cand_hash = _hash_recovery_code(code)
                        for idx, stored in enumerate(rec_hashes):
                            if hmac.compare_digest(stored, cand_hash):
                                rec_hashes.pop(idx)
                                used_recovery = True
                                break

                    if matched_step is None and not used_recovery:
                        new_failed = int(failed) + 1
                        new_locked = None
                        if new_failed >= MAX_MFA_FAILURES:
                            new_locked = now_dt + timedelta(seconds=LOCKOUT_SECONDS)
                            new_failed = 0
                        cur.execute(
                            """
                            UPDATE user_mfa
                            SET failed_attempts = %s, locked_until = %s
                            WHERE user_id = %s
                            """,
                            (new_failed, new_locked, user_id),
                        )
                        err = IdentityError(
                            "MFA temporarily locked due to repeated failures"
                            if new_locked is not None
                            else "Invalid or replayed MFA code"
                        )
                    else:
                        new_last_step = matched_step if matched_step is not None else last_step
                        cur.execute(
                            """
                            UPDATE user_mfa
                            SET enabled = TRUE,
                                confirmed_at = COALESCE(confirmed_at, %s),
                                recovery_hashes_json = %s::jsonb,
                                failed_attempts = 0,
                                locked_until = NULL,
                                last_used_step = %s
                            WHERE user_id = %s
                            """,
                            (now_dt, json.dumps(rec_hashes), new_last_step, user_id),
                        )
                        if session_token_hash:
                            cur.execute(
                                """
                                UPDATE auth_sessions
                                SET mfa_verified_at = %s,
                                    auth_methods = '["pwd","mfa"]'::jsonb
                                WHERE token_hash = %s AND user_id = %s AND revoked = FALSE
                                """,
                                (now_dt, session_token_hash, user_id),
                            )
                        result = {
                            "verified": True,
                            "enabled": True,
                            "method": "recovery_code" if used_recovery else "totp",
                            "recovery_codes_remaining": len(rec_hashes),
                            "mfa_verified_at": now_dt.isoformat(),
                            "auth_methods": ["pwd", "mfa"],
                        }
        if err is not None:
            raise err
        assert result is not None
        return result

    def _verify_memory(
        self,
        user_id: str,
        code: str,
        *,
        confirm_mode: bool,
        session_token_hash: str | None,
        now_dt: datetime,
        now_ts: float | None,
    ) -> dict[str, Any]:
        with self._lock:
            rec = self._mem_records.get(user_id)
            if not rec:
                raise IdentityError("MFA is not enrolled for this user")
            if not confirm_mode and not rec["enabled"]:
                raise IdentityError("MFA enrollment is not yet confirmed")
            if rec["locked_until"] is not None and now_dt < rec["locked_until"]:
                raise IdentityError("MFA temporarily locked due to repeated failures")

            matched_step = _match_totp_step(
                self._totp,
                rec["secret_b32"],
                code,
                last_used_step=rec["last_used_step"],
                now_ts=now_ts,
            )
            used_recovery = False
            if matched_step is None and not confirm_mode:
                cand_hash = _hash_recovery_code(code)
                for idx, stored in enumerate(rec["recovery_hashes"]):
                    if hmac.compare_digest(stored, cand_hash):
                        rec["recovery_hashes"].pop(idx)
                        used_recovery = True
                        break

            if matched_step is None and not used_recovery:
                rec["failed_attempts"] += 1
                if rec["failed_attempts"] >= MAX_MFA_FAILURES:
                    rec["locked_until"] = now_dt + timedelta(seconds=LOCKOUT_SECONDS)
                    rec["failed_attempts"] = 0
                    raise IdentityError("MFA temporarily locked due to repeated failures")
                raise IdentityError("Invalid or replayed MFA code")

            rec["enabled"] = True
            if rec["confirmed_at"] is None:
                rec["confirmed_at"] = now_dt
            rec["failed_attempts"] = 0
            rec["locked_until"] = None
            if matched_step is not None:
                rec["last_used_step"] = matched_step
            if session_token_hash:
                self._mem_sessions[session_token_hash] = {
                    "mfa_verified_at": now_dt,
                    "auth_methods": ["pwd", "mfa"],
                }
            return {
                "verified": True,
                "enabled": True,
                "method": "recovery_code" if used_recovery else "totp",
                "recovery_codes_remaining": len(rec["recovery_hashes"]),
                "mfa_verified_at": now_dt.isoformat(),
                "auth_methods": ["pwd", "mfa"],
            }

    def disable(self, user_id: str, code: str, *, now_ts: float | None = None) -> dict[str, Any]:
        """Verify current TOTP/recovery code, then disable MFA and require re-login."""
        self.verify(user_id, code, now_ts=now_ts)
        if self._use_postgres:
            from packages.db.connection import pooled_connection

            with pooled_connection() as conn:
                with conn:
                    with conn.cursor() as cur:
                        cur.execute("DELETE FROM user_mfa WHERE user_id = %s", (user_id,))
                        cur.execute(
                            "UPDATE users SET auth_version = auth_version + 1 WHERE id = %s",
                            (user_id,),
                        )
                        cur.execute(
                            "UPDATE auth_sessions SET revoked = TRUE WHERE user_id = %s",
                            (user_id,),
                        )
        else:
            with self._lock:
                self._mem_records.pop(user_id, None)
        return {"enabled": False, "sessions_revoked": True}

    def require_step_up_if_enabled(
        self,
        user_id: str,
        session_token_hash: str | None,
        *,
        role: str | None = None,
        require_for_privileged: bool | None = None,
        max_age_seconds: int = 300,
    ) -> None:
        """Enforce recent MFA verification on privileged operations.

        When `require_for_privileged` (or env `VERIDICT_REQUIRE_PRIVILEGED_MFA=true`)
        is active and `role` is `approver`/`admin`, unenrolled users are DENIED
        until they enroll and verify MFA (initial login remains allowed for enrollment).
        """
        import os

        enforce_priv = require_for_privileged
        if enforce_priv is None:
            env_val = os.getenv("VERIDICT_REQUIRE_PRIVILEGED_MFA")
            if env_val is not None:
                enforce_priv = env_val.strip().lower() in {"1", "true", "yes", "on"}
            else:
                # Default ON in production; explicit opt-out required for dev convenience.
                enforce_priv = os.getenv("VERIDICT_ENV", "development").strip().lower() == "production"
        is_privileged = (role or "").lower() in {"approver", "admin"}

        st = self.status(user_id)
        if not st.get("enabled"):
            if enforce_priv and is_privileged:
                raise IdentityError(
                    "MFA enrollment and recent verification required for privileged actions"
                )
            return
        if not session_token_hash:
            raise IdentityError("Recent MFA step-up authentication required")
        now_dt = datetime.now(timezone.utc)
        verified_at: datetime | None = None
        if self._use_postgres:
            from packages.db.connection import pooled_connection

            with pooled_connection() as conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT mfa_verified_at FROM auth_sessions WHERE token_hash = %s AND user_id = %s AND revoked = FALSE",
                    (session_token_hash, user_id),
                )
                row = cur.fetchone()
                verified_at = row[0] if row else None
        else:
            with self._lock:
                sess = self._mem_sessions.get(session_token_hash)
                verified_at = sess.get("mfa_verified_at") if sess else None
        if verified_at is None or (now_dt - verified_at).total_seconds() > max_age_seconds:
            raise IdentityError("Recent MFA step-up authentication required")
