"""Idempotent SQL migration runner with advisory locking and immutable checksums."""

from __future__ import annotations

import hashlib
import os

import psycopg
from dotenv import load_dotenv

from packages.core.config import MIGRATIONS_DIR

load_dotenv()

# Stable 64-bit advisory lock key for VERIDICT schema migrations.
MIGRATION_ADVISORY_LOCK_KEY = 7_418_293_650_112


def compute_migration_checksum(sql_text: str) -> str:
    """Compute canonical SHA-256 checksum (LF-normalized) for a migration file."""
    normalized = sql_text.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _migration_url() -> str:
    url = os.getenv("MIGRATION_DATABASE_URL") or os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "MIGRATION_DATABASE_URL or DATABASE_URL is missing. Add it to your .env file."
        )
    return url


def migrate() -> list[str]:
    """Apply pending SQL migrations under a PostgreSQL advisory lock with checksum verification."""
    url = _migration_url()
    applied: list[str] = []
    # Connect without register_vector so 0001 can create the extension on a clean DB.
    conn = psycopg.connect(url, connect_timeout=5)
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", (MIGRATION_ADVISORY_LOCK_KEY,))
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version          TEXT PRIMARY KEY,
                        applied_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
                        checksum_sha256  TEXT
                    )
                    """
                )
                cur.execute(
                    "ALTER TABLE schema_migrations ADD COLUMN IF NOT EXISTS checksum_sha256 TEXT"
                )
                cur.execute("SELECT version, checksum_sha256 FROM schema_migrations")
                existing = {row[0]: row[1] for row in cur.fetchall()}

                for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
                    version = path.stem
                    sql_text = path.read_text(encoding="utf-8")
                    checksum = compute_migration_checksum(sql_text)
                    if version in existing:
                        stored_checksum = existing[version]
                        if stored_checksum is None:
                            # Backfill checksum once for legacy rows applied prior to 0011.
                            cur.execute(
                                "UPDATE schema_migrations SET checksum_sha256 = %s WHERE version = %s",
                                (checksum, version),
                            )
                        elif stored_checksum != checksum:
                            raise RuntimeError(
                                f"Migration checksum mismatch for {version}: "
                                f"expected {stored_checksum}, found {checksum}. "
                                "Never edit applied migrations; add a new additive migration."
                            )
                        continue
                    cur.execute(sql_text)
                    cur.execute(
                        "INSERT INTO schema_migrations (version, checksum_sha256) VALUES (%s, %s)",
                        (version, checksum),
                    )
                    applied.append(version)
    finally:
        conn.close()
    return applied


def verify_schema_compatible(url: str | None = None) -> tuple[bool, str]:
    """Verify the connected database has all repository migrations applied and intact."""
    target = url or os.getenv("DATABASE_URL")
    if not target:
        return False, "DATABASE_URL not configured"
    expected: dict[str, str] = {}
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        expected[path.stem] = compute_migration_checksum(path.read_text(encoding="utf-8"))
    try:
        with psycopg.connect(target, connect_timeout=5) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT version, checksum_sha256 FROM schema_migrations ORDER BY version"
                )
                rows = dict(cur.fetchall())
    except psycopg.Error as exc:
        return False, f"schema check failed: {type(exc).__name__}"
    missing = sorted(set(expected) - set(rows))
    if missing:
        return False, f"missing migrations: {', '.join(missing)}"
    mismatched = sorted(
        v for v, c in expected.items() if rows.get(v) is not None and rows[v] != c
    )
    if mismatched:
        return False, f"checksum mismatch: {', '.join(mismatched)}"
    return True, f"ok ({len(expected)} migrations)"


if __name__ == "__main__":
    print("Applied migrations:", migrate())
