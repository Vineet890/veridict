"""Scheduled safe retention maintenance CLI (FIN-10).

Defaults to --dry-run. NEVER touches immutable governance/audit tables
(`audit_events`, `audit_checkpoints`, `approval_actions`, `policy_versions`,
`calculation_runs`).

Usage:
    uv run python -m scripts.maintenance --dry-run
    uv run python -m scripts.maintenance --apply --checkpoint-days 30
"""

from __future__ import annotations

import argparse
import json

from dotenv import load_dotenv

from packages.core.retention import (
    DEFAULT_CHECKPOINT_RETENTION_DAYS,
    IMMUTABLE_RETENTION_TABLES,
)

load_dotenv()


def run_maintenance(*, apply: bool, checkpoint_days: int) -> dict:
    if checkpoint_days < 1:
        raise ValueError("checkpoint_days must be >= 1")
    from packages.db.connection import pooled_connection

    with pooled_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM auth_sessions WHERE expires_at < now() OR revoked = TRUE"
            )
            expired_sessions = int(cur.fetchone()[0])
            cur.execute("SELECT count(*) FROM idempotency_keys WHERE expires_at < now()")
            expired_idem = int(cur.fetchone()[0])
            if not apply:
                return {
                    "mode": "dry_run",
                    "checkpoint_retention_days": checkpoint_days,
                    "immutable_protected_tables": sorted(IMMUTABLE_RETENTION_TABLES),
                    "would_prune_sessions": expired_sessions,
                    "would_prune_idempotency_keys": expired_idem,
                }
            cur.execute("DELETE FROM auth_sessions WHERE expires_at < now() OR revoked = TRUE")
            pruned_sessions = cur.rowcount
            cur.execute("DELETE FROM idempotency_keys WHERE expires_at < now()")
            pruned_idem = cur.rowcount
        conn.commit()
    return {
        "mode": "applied",
        "checkpoint_retention_days": checkpoint_days,
        "immutable_protected_tables": sorted(IMMUTABLE_RETENTION_TABLES),
        "pruned_sessions": pruned_sessions,
        "pruned_idempotency_keys": pruned_idem,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="VERIDICT safe retention maintenance")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dry-run", action="store_true", default=True)
    group.add_argument("--apply", action="store_true", default=False)
    parser.add_argument(
        "--checkpoint-days",
        type=int,
        default=DEFAULT_CHECKPOINT_RETENTION_DAYS,
    )
    args = parser.parse_args()
    print(json.dumps(run_maintenance(apply=args.apply, checkpoint_days=args.checkpoint_days), indent=2))


if __name__ == "__main__":
    main()
