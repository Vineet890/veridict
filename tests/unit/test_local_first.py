"""Unit tests for local-first completion controls (finalspecremaining.md)."""

from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from fastapi.testclient import TestClient

from packages.core.auth import AuthService
from packages.core.backtest import BacktestSample, run_chronological_backtest
from packages.core.config import Settings
from packages.core.contracts import Role
from packages.core.enterprise_iam import IdentityError, TotpMfaService
from packages.core.local_ed25519 import LocalFileEd25519Provider
from packages.core.local_mfa import LocalMfaManager
from packages.core.profiles import (
    get_capabilities,
    get_deployment_profile,
    validate_profile_requirements,
)
from packages.core.service import InvestigationService
from scripts.backup_restore import decrypt_file, encrypt_file
from services.api.main import create_app


def test_local_profile_works_without_cloud_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "VERIDICT_PROFILE",
        "VERIDICT_KMS_BACKEND",
        "VERIDICT_WORM_BUCKET",
        "VERIDICT_OIDC_ISSUER",
        "GROQ_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
    ):
        monkeypatch.delenv(var, raising=False)

    assert get_deployment_profile() == "local"
    validate_profile_requirements()
    caps = get_capabilities()
    assert caps["profile"] == "local"
    assert caps["cloud_credentials_required"] is False
    assert caps["capabilities"]["mfa_local_totp"]["status"] == "available"
    assert caps["capabilities"]["checkpoint_signing"]["status"] == "available_local_ed25519"
    assert caps["capabilities"]["audit_worm_anchor"]["status"] == "local_export_only"
    assert caps["capabilities"]["llm_provider"]["status"] == "unavailable_abstain_only"
    serialized = json.dumps(caps)
    assert "SECRET" not in serialized.upper()
    assert "TOKEN" not in serialized.upper()


def test_enterprise_cloud_profile_fails_closed_without_external_controls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VERIDICT_PROFILE", "enterprise_cloud")
    monkeypatch.delenv("VERIDICT_KMS_BACKEND", raising=False)
    monkeypatch.delenv("VERIDICT_WORM_BUCKET", raising=False)
    monkeypatch.delenv("VERIDICT_OIDC_ISSUER", raising=False)

    with pytest.raises(RuntimeError, match="will not silently fall back"):
        validate_profile_requirements()


def test_local_ed25519_rotate_verify_tamper_revoke_and_export(tmp_path: Path) -> None:
    provider = LocalFileEd25519Provider(tmp_path / "keys", initial_key_id="k1")
    cp1 = provider.sign_checkpoint(sequence=1, record_hash="abc123")
    assert cp1["is_hsm_backed"] is False
    assert provider.verify_checkpoint(cp1) is True

    # Tampered hash fails verification.
    bad = dict(cp1, record_hash="tampered")
    assert provider.verify_checkpoint(bad) is False

    # Rotate to k2: k1 becomes RETIRED (still verifies old checkpoint), k2 signs new.
    provider.rotate_key("k2")
    assert provider.active_key_id == "k2"
    assert provider.verify_checkpoint(cp1) is True
    cp2 = provider.sign_checkpoint(sequence=2, record_hash="def456")
    assert cp2["key_id"] == "k2"
    assert provider.verify_checkpoint(cp2) is True

    # Persistence across reload.
    reloaded = LocalFileEd25519Provider(tmp_path / "keys")
    assert reloaded.active_key_id == "k2"
    assert reloaded.verify_checkpoint(cp1) is True
    assert reloaded.verify_checkpoint(cp2) is True

    # JSONL export writes valid append-only line.
    export_file = tmp_path / "checkpoints.jsonl"
    reloaded.export_checkpoint_jsonl(cp2, export_file)
    lines = export_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["sequence"] == 2

    # Revoking k1 deletes its private key and fails verification.
    reloaded.revoke_key("k1")
    assert reloaded.verify_checkpoint(cp1) is False
    assert reloaded.verify_checkpoint(cp2) is True


def test_chronological_backtest_excludes_future_and_reports_baselines() -> None:
    cutoff = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    samples = [
        BacktestSample(
            sample_id="s1",
            event_time=datetime(2026, 5, 1, 12, 0, tzinfo=timezone.utc),
            available_at=datetime(2026, 5, 1, 13, 0, tzinfo=timezone.utc),
            predicted_impact=Decimal("0.04"),
            realized_drop=Decimal("0.03"),
        ),
        BacktestSample(
            sample_id="s2-future-event",
            event_time=datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc),
            available_at=datetime(2026, 7, 1, 13, 0, tzinfo=timezone.utc),
            predicted_impact=Decimal("0.90"),
            realized_drop=Decimal("0.90"),
        ),
        BacktestSample(
            sample_id="s3-late-available",
            event_time=datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc),
            available_at=datetime(2026, 6, 2, 0, 0, tzinfo=timezone.utc),
            predicted_impact=Decimal("0.50"),
            realized_drop=Decimal("0.50"),
        ),
    ]
    res = run_chronological_backtest(samples, as_of_cutoff=cutoff, is_synthetic=True)
    assert res["is_synthetic"] is True
    assert "Synthetic" in res["warning"]
    assert res["eligible_count"] == 1
    assert res["excluded_future_count"] == 2
    assert res["metrics"]["model_mae"] == "0.0100"
    assert res["baselines"]["constant_mae"] == "0.0200"
    assert res["baselines"]["zero_shock_mae"] == "0.0300"
    assert res["baselines"]["beats_constant_baseline"] is True


def test_backup_restore_roundtrip_and_tamper_rejection(tmp_path: Path) -> None:
    key = os.urandom(32)
    plain = tmp_path / "sample.dump"
    enc = tmp_path / "sample.enc"
    restored = tmp_path / "restored.dump"
    plain.write_bytes(b"VERIDICT-LOCAL-BACKUP-PAYLOAD-" * 100)

    meta_enc = encrypt_file(plain, enc, key)
    assert meta_enc["scope"] == "SAME_MACHINE_LOCAL_ONLY"
    assert meta_enc["algorithm"] == "AES-256-GCM"

    meta_dec = decrypt_file(enc, restored, key)
    assert meta_dec["restored_sha256"] == meta_enc["plaintext_sha256"]
    assert restored.read_bytes() == plain.read_bytes()

    # Tampered ciphertext fails AES-GCM authentication.
    blob = bytearray(enc.read_bytes())
    blob[-1] ^= 0xFF
    enc.write_bytes(bytes(blob))
    with pytest.raises(InvalidTag):
        decrypt_file(enc, tmp_path / "bad.dump", key)

    # Wrong magic header fails fast.
    bad_hdr = tmp_path / "bad_hdr.enc"
    bad_hdr.write_bytes(b"XXXX" + b"\x00" * 40)
    with pytest.raises(ValueError, match="magic header"):
        decrypt_file(bad_hdr, tmp_path / "bad2.dump", key)

    # Sanity check base64 key decoding shape (32 bytes).
    assert len(base64.b64decode(base64.b64encode(key))) == 32


def test_mfa_manager_replay_recovery_and_lockout() -> None:
    mgr = LocalMfaManager(use_postgres=False)
    totp = TotpMfaService()
    t0 = 1_700_000_000.0
    enrolled = mgr.enroll("u-1", "alice")
    assert enrolled["otpauth_uri"].startswith("otpauth://totp/")
    code = totp.current_code(enrolled["secret_b32"], now_ts=t0)

    conf = mgr.confirm("u-1", code, session_token_hash="tok-1", now_ts=t0)
    assert conf["verified"] is True
    assert conf["auth_methods"] == ["pwd", "mfa"]

    # Re-enroll while enabled is blocked.
    with pytest.raises(ValueError, match="already enabled"):
        mgr.enroll("u-1", "alice")

    # Replay same code / same step blocked.
    with pytest.raises(IdentityError):
        mgr.verify("u-1", code, now_ts=t0)

    # Single-use recovery code works once, then fails.
    rc = enrolled["recovery_codes"][0]
    rec_res = mgr.verify("u-1", rc, now_ts=t0 + 60)
    assert rec_res["method"] == "recovery_code"
    assert rec_res["recovery_codes_remaining"] == 7
    with pytest.raises(IdentityError):
        mgr.verify("u-1", rc, now_ts=t0 + 60)

    # Five invalid codes lock out account.
    for _ in range(5):
        with pytest.raises(IdentityError):
            mgr.verify("u-1", "000000", now_ts=t0 + 120)
    valid_later = totp.current_code(enrolled["secret_b32"], now_ts=t0 + 120)
    with pytest.raises(IdentityError, match="locked"):
        mgr.verify("u-1", valid_later, now_ts=t0 + 120)


def test_capabilities_and_mfa_api_routes() -> None:
    auth = AuthService()
    auth.create_user(username="analyst", password="StrongPass!123", role=Role.ANALYST)
    app = create_app(
        settings=Settings(env="test", auth_disabled_loopback_dev=False),
        auth_service=auth,
        investigation_service=InvestigationService(),
    )
    client = TestClient(app)
    login = client.post("/auth/login", json={"username": "analyst", "password": "StrongPass!123"})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    caps = client.get("/system/capabilities", headers=headers)
    assert caps.status_code == 200
    assert caps.json()["capabilities"]["mfa_local_totp"]["status"] == "available"

    st0 = client.get("/auth/mfa/status", headers=headers)
    assert st0.status_code == 200 and st0.json()["enabled"] is False

    enr = client.post("/auth/mfa/enroll", headers=headers)
    assert enr.status_code == 200
    secret = enr.json()["secret_b32"]
    code = TotpMfaService().current_code(secret)

    cf = client.post("/auth/mfa/confirm", headers=headers, json={"code": code})
    assert cf.status_code == 200 and cf.json()["enabled"] is True

    # Replay fails with 401.
    rep = client.post("/auth/mfa/verify", headers=headers, json={"code": code})
    assert rep.status_code == 401

    # Already-enabled re-enroll fails with 409.
    again = client.post("/auth/mfa/enroll", headers=headers)
    assert again.status_code == 409

    # Disable requires a valid MFA/recovery code; invalid code fails with 401.
    bad_dis = client.post("/auth/mfa/disable", headers=headers, json={"code": "000000"})
    assert bad_dis.status_code == 401
    rc = enr.json()["recovery_codes"][0]
    ok_dis = client.post("/auth/mfa/disable", headers=headers, json={"code": rc})
    assert ok_dis.status_code == 200 and ok_dis.json()["enabled"] is False


def test_checkpoint_sign_api_route_and_step_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VERIDICT_KEY_DIR", str(tmp_path / "keys"))
    auth = AuthService()
    auth.create_user(username="admin", password="StrongPass!123", role=Role.ADMIN)
    app = create_app(
        settings=Settings(env="test", auth_disabled_loopback_dev=False),
        auth_service=auth,
        investigation_service=InvestigationService(),
    )
    client = TestClient(app)
    login = client.post("/auth/login", json={"username": "admin", "password": "StrongPass!123"})
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # Sign succeeds when MFA is not enabled.
    cp = client.post("/audit/checkpoints/sign", headers=headers)
    assert cp.status_code == 200
    assert cp.json()["algorithm"] == "ed25519"
    assert cp.json()["is_hsm_backed"] is False

    # Enforce privileged MFA policy: unenrolled admin is BLOCKED on privileged ops.
    monkeypatch.setenv("VERIDICT_REQUIRE_PRIVILEGED_MFA", "true")
    assert client.post("/audit/checkpoints/sign", headers=headers).status_code == 401
    assert client.post("/audit/keys/rotate", headers=headers).status_code == 401
    assert (
        client.post(
            "/policies",
            headers=headers,
            json={"version": "v9.9.9"},
        ).status_code
        == 401
    )

    # Enroll & confirm MFA -> fresh step-up succeeds on privileged ops!
    enr = client.post("/auth/mfa/enroll", headers=headers)
    assert enr.status_code == 200
    code = TotpMfaService().current_code(enr.json()["secret_b32"])
    assert client.post("/auth/mfa/confirm", headers=headers, json={"code": code}).status_code == 200
    assert client.post("/audit/checkpoints/sign", headers=headers).status_code == 200
    rot = client.post("/audit/keys/rotate", headers=headers)
    assert rot.status_code == 200 and rot.json()["status"] == "ACTIVE"


def test_checkpoint_refuses_invalid_chain_and_detects_history_anomalies(tmp_path: Path) -> None:
    from scripts.checkpoint_tool import verify_jsonl

    # Empty JSONL must be rejected.
    provider = LocalFileEd25519Provider(tmp_path / "keys")
    empty_file = tmp_path / "empty.jsonl"
    empty_file.write_text("", encoding="utf-8")
    assert verify_jsonl(provider, empty_file)["valid"] is False

    # Out-of-order sequences and conflicting duplicate sequences must be rejected.
    cp1 = provider.sign_checkpoint(sequence=10, record_hash="h10")
    cp2 = provider.sign_checkpoint(sequence=11, record_hash="h11")
    cp1_dup = provider.sign_checkpoint(sequence=10, record_hash="h10-conflict")

    oo = tmp_path / "oo.jsonl"
    oo.write_text(json.dumps(cp2) + "\n" + json.dumps(cp1) + "\n", encoding="utf-8")
    assert verify_jsonl(provider, oo)["valid"] is False

    dup = tmp_path / "dup.jsonl"
    dup.write_text(json.dumps(cp1) + "\n" + json.dumps(cp1_dup) + "\n", encoding="utf-8")
    assert verify_jsonl(provider, dup)["valid"] is False

    # Missing trusted anchor detects truncation.
    ok_file = tmp_path / "ok.jsonl"
    ok_file.write_text(json.dumps(cp1) + "\n", encoding="utf-8")
    assert verify_jsonl(provider, ok_file, trusted_sequence=10, trusted_hash="h10")["valid"] is True
    assert verify_jsonl(provider, ok_file, trusted_sequence=11, trusted_hash="h11")["valid"] is False

    # API must refuse to sign an invalid audit chain (HTTP 409).
    svc = InvestigationService()
    svc.audit_log.append({"k": "v"}, actor_type="user", actor_id="a", event_type="test.ev")
    # Tamper record payload hash directly in memory log.
    svc.audit_log._records[0].record_hash = "tampered-hash"  # noqa: SLF001
    auth = AuthService()
    auth.create_user(username="adm", password="StrongPass!123", role=Role.ADMIN)
    app = create_app(
        settings=Settings(env="test", auth_disabled_loopback_dev=False),
        auth_service=auth,
        investigation_service=svc,
    )
    client = TestClient(app)
    hdrs = {
        "Authorization": f"Bearer {client.post('/auth/login', json={'username': 'adm', 'password': 'StrongPass!123'}).json()['access_token']}"
    }
    bad_sign = client.post("/audit/checkpoints/sign", headers=hdrs)
    assert bad_sign.status_code == 409
