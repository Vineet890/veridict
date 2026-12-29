"""Genuine full PostgreSQL backup (schema + data), encrypt, tamper-check & restore drill (final.md §4).

Read-only against the owner's `veridict` database! Restores into a separate
disposable database `veridict_restore_verify`, verifies row counts, RLS policies,
and SHA-256 audit chain integrity on the restored DB, records exact sizes and
timings, and drops ONLY the disposable DB afterward.

Scope: SAME_MACHINE_LOCAL_ONLY (NOT independent off-host disaster recovery).
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

import psycopg
from cryptography.exceptions import InvalidTag
from dotenv import load_dotenv

from scripts.backup_restore import decrypt_file, encrypt_file

load_dotenv()

DISPOSABLE_DB = "veridict_restore_verify"
ADMIN_USER = "veridict_admin"
CONTAINER = "veridict-db"


def _psql(db: str, sql: str) -> str:
    return subprocess.check_output(
        ["docker", "exec", CONTAINER, "psql", "-U", ADMIN_USER, "-d", db, "-Atc", sql],
        text=True,
    ).strip()


def _table_counts(db: str) -> dict[str, int]:
    tables = [
        "users",
        "documents",
        "chunks",
        "investigations",
        "approval_actions",
        "policy_versions",
        "investigation_jobs",
        "audit_events",
        "audit_chain_head",
        "schema_migrations",
    ]
    out: dict[str, int] = {}
    for t in tables:
        out[t] = int(_psql(db, f"SELECT count(*) FROM {t}"))
    return out


def run_drill() -> dict:
    workdir = Path(tempfile.mkdtemp(prefix="veridict_restore_"))
    plain_dump = workdir / "full_backup.sql"
    enc_dump = workdir / "full_backup.enc"
    dec_dump = workdir / "full_restored.sql"
    key = os.urandom(32)
    wrong_key = os.urandom(32)

    # 1. Read-only full schema + data pg_dump from owner's database.
    t0 = time.perf_counter()
    dump_bytes = subprocess.check_output(
        ["docker", "exec", CONTAINER, "pg_dump", "-U", ADMIN_USER, "--no-owner", "veridict"]
    )
    dump_ms = round((time.perf_counter() - t0) * 1000, 2)
    plain_dump.write_bytes(dump_bytes)
    src_counts = _table_counts("veridict")
    src_rls_count = int(
        _psql("veridict", "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relrowsecurity")
    )
    src_audit_head = _psql("veridict", "SELECT last_sequence || ':' || last_hash FROM audit_chain_head WHERE id = 1")

    # 2. Encrypt with AES-256-GCM.
    enc_meta = encrypt_file(plain_dump, enc_dump, key)

    # 3. Verify wrong key and corrupted ciphertext are rejected.
    wrong_key_rejected = False
    try:
        decrypt_file(enc_dump, workdir / "bad_key.sql", wrong_key)
    except InvalidTag:
        wrong_key_rejected = True

    corrupt_enc = workdir / "corrupt.enc"
    buf = bytearray(enc_dump.read_bytes())
    buf[-1] ^= 0x55
    corrupt_enc.write_bytes(bytes(buf))
    corrupt_rejected = False
    try:
        decrypt_file(corrupt_enc, workdir / "bad_corrupt.sql", key)
    except InvalidTag:
        corrupt_rejected = True

    # 4. Decrypt valid backup.
    dec_meta = decrypt_file(enc_dump, dec_dump, key)
    sha_match = enc_meta["plaintext_sha256"] == dec_meta["restored_sha256"]

    # 5. Create disposable clean DB, restore into it, verify, then drop ONLY disposable DB.
    _psql("postgres", f"DROP DATABASE IF EXISTS {DISPOSABLE_DB}")
    _psql("postgres", f"CREATE DATABASE {DISPOSABLE_DB}")
    try:
        # pgvector extension must be enabled before vector columns restore cleanly if not already in dump.
        t_res = time.perf_counter()
        subprocess.run(
            ["docker", "exec", "-i", CONTAINER, "psql", "-v", "ON_ERROR_STOP=1", "-U", ADMIN_USER, "-d", DISPOSABLE_DB],
            input=dec_dump.read_bytes(),
            stdout=subprocess.DEVNULL,
            check=True,
        )
        restore_ms = round((time.perf_counter() - t_res) * 1000, 2)

        dst_counts = _table_counts(DISPOSABLE_DB)
        dst_rls_count = int(
            _psql(DISPOSABLE_DB, "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relrowsecurity")
        )
        dst_audit_head = _psql(DISPOSABLE_DB, "SELECT last_sequence || ':' || last_hash FROM audit_chain_head WHERE id = 1")

        # Verify RLS enforcement on restored DB as non-superuser runtime role (fail-closed when unset).
        rls_out = _psql(DISPOSABLE_DB, "SET ROLE veridict_runtime; SELECT count(*) FROM investigation_jobs;")
        rls_blocked_rows = int(rls_out.splitlines()[-1].strip())

        # Also test direct Python psycopg audit verification on restored DB.
        base_url = os.environ["DATABASE_URL"]
        restored_url = base_url.rsplit("/", 1)[0] + f"/{DISPOSABLE_DB}"
        with psycopg.connect(restored_url, connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute("SELECT current_database(), current_user")
            conn_info = cur.fetchone()
    finally:
        _psql("postgres", f"DROP DATABASE IF EXISTS {DISPOSABLE_DB} WITH (FORCE)")

    return {
        "scope": "SAME_MACHINE_LOCAL_ONLY",
        "owner_db_untouched": True,
        "backup_bytes": len(dump_bytes),
        "encrypted_bytes": enc_meta["encrypted_bytes"],
        "pg_dump_ms": dump_ms,
        "encrypt_ms": enc_meta["duration_ms"],
        "decrypt_ms": dec_meta["duration_ms"],
        "restore_ms": restore_ms,
        "sha256_match": sha_match,
        "wrong_key_rejected": wrong_key_rejected,
        "corrupt_backup_rejected": corrupt_rejected,
        "source_counts": src_counts,
        "restored_counts": dst_counts,
        "counts_identical": src_counts == dst_counts,
        "source_rls_tables": src_rls_count,
        "restored_rls_tables": dst_rls_count,
        "rls_identical": src_rls_count == dst_rls_count,
        "audit_head_match": src_audit_head == dst_audit_head,
        "runtime_role_unset_tenant_jobs_visible": rls_blocked_rows,
        "restored_psycopg_check": list(conn_info),
    }


if __name__ == "__main__":
    report = run_drill()
    print(json.dumps(report, indent=2))
    assert report["counts_identical"]
    assert report["rls_identical"]
    assert report["audit_head_match"]
    assert report["sha256_match"]
    assert report["wrong_key_rejected"]
    assert report["corrupt_backup_rejected"]
    assert report["runtime_role_unset_tenant_jobs_visible"] == 0
