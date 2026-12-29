"""Explicit local-first deployment profiles and runtime capability reporting.

Profiles:
- ``local`` (default): zero cloud credentials required; local Postgres, Redis,
  Argon2id + TOTP MFA, local Ed25519 signing, encrypted local backups.
- ``self_hosted`` (optional): adds optional Caddy local TLS, Prometheus, Grafana,
  Keycloak/OpenBao integration hooks via docker-compose.selfhosted.yml.
- ``enterprise_cloud`` (optional): strictly fails closed if external KMS, WORM
  object storage, or OIDC IdP settings are missing. Never silently downgrades
  to weaker local providers.
"""

from __future__ import annotations

import os
from typing import Any, Literal

DeploymentProfile = Literal["local", "self_hosted", "enterprise_cloud"]

VALID_PROFILES = frozenset({"local", "self_hosted", "enterprise_cloud"})


def get_deployment_profile() -> DeploymentProfile:
    raw = os.getenv("VERIDICT_PROFILE", "local").strip().lower() or "local"
    if raw not in VALID_PROFILES:
        raise RuntimeError(
            f"Invalid VERIDICT_PROFILE={raw!r}. Expected one of: local, self_hosted, enterprise_cloud."
        )
    return raw  # type: ignore[return-value]


def validate_profile_requirements(profile: DeploymentProfile | None = None) -> None:
    """Fail closed in enterprise_cloud mode when required external controls are absent."""
    active = profile or get_deployment_profile()
    if active != "enterprise_cloud":
        return
    required = {
        "VERIDICT_KMS_BACKEND": "External KMS/HSM provider identifier",
        "VERIDICT_WORM_BUCKET": "External object-lock WORM checkpoint bucket",
        "VERIDICT_OIDC_ISSUER": "Enterprise OIDC issuer URL",
    }
    missing = [
        f"{name} ({desc})"
        for name, desc in required.items()
        if not (os.getenv(name) or "").strip()
    ]
    if missing:
        raise RuntimeError(
            "VERIDICT_PROFILE=enterprise_cloud requires external controls (will not silently "
            f"fall back to local providers): {', '.join(missing)}"
        )


def get_capabilities() -> dict[str, Any]:
    """Return accurate, secret-free capability status for startup checks and UI badges."""
    profile = get_deployment_profile()
    has_groq = bool((os.getenv("GROQ_API_KEY") or "").strip()) and "REPLACE_WITH" not in (
        os.getenv("GROQ_API_KEY") or ""
    ).upper()
    has_oidc = bool((os.getenv("VERIDICT_OIDC_ISSUER") or "").strip())
    has_ext_kms = bool((os.getenv("VERIDICT_KMS_BACKEND") or "").strip())
    has_worm = bool((os.getenv("VERIDICT_WORM_BUCKET") or "").strip())
    has_redis_enabled = os.getenv("VERIDICT_REDIS_ENABLED", "true").strip().lower() not in {
        "0", "false", "no", "off",
    }
    return {
        "profile": profile,
        "cloud_credentials_required": profile == "enterprise_cloud",
        "capabilities": {
            "auth_local_argon2": {"status": "available", "detail": "Local Argon2id + revocable sessions"},
            "mfa_local_totp": {"status": "available", "detail": "RFC 6238 TOTP + hashed recovery codes"},
            "oidc_sso": {
                "status": "configured" if has_oidc else "optional_unconfigured",
                "detail": "External/Keycloak OIDC" if has_oidc else "Not configured (local auth active)",
            },
            "checkpoint_signing": {
                "status": "configured_external" if has_ext_kms else "available_local_ed25519",
                "detail": "External KMS" if has_ext_kms else "Local Ed25519 file keyring (not HSM-backed)",
            },
            "audit_worm_anchor": {
                "status": "configured_external" if has_worm else "local_export_only",
                "detail": "External Object Lock" if has_worm else "Local append-only DB + JSONL export (not independent WORM)",
            },
            "llm_provider": {
                "status": "configured" if has_groq else "unavailable_abstain_only",
                "detail": "Groq configured" if has_groq else "No external LLM key (deterministic abstention / demo mode)",
            },
            "redis_cache": {
                "status": "enabled" if has_redis_enabled else "disabled",
                "detail": "Fail-open cache & optional distributed rate limits",
            },
            "backups": {
                "status": "available_local_encrypted",
                "detail": "AES-256-GCM local backup/restore CLI (scripts/backup_restore.py)",
            },
        },
    }
