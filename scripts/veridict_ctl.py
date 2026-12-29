"""Cross-platform local task runner for VERIDICT (Windows & Linux, OPS-05).

Provides one simple CLI without requiring bash/make or paid cloud tooling.

Usage:
    uv run python -m scripts.veridict_ctl status
    uv run python -m scripts.veridict_ctl check-env
    uv run python -m scripts.veridict_ctl migrate
    uv run python -m scripts.veridict_ctl maintenance --dry-run
    uv run python -m scripts.veridict_ctl checkpoint-verify --key-dir .veridict_keys --file cp.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def cmd_check_env() -> None:
    from packages.core.profiles import get_capabilities, validate_profile_requirements

    validate_profile_requirements()
    caps = get_capabilities()
    has_db = bool((os.getenv("DATABASE_URL") or "").strip())
    print(
        json.dumps(
            {
                "database_url_configured": has_db,
                "profile": caps["profile"],
                "cloud_credentials_required": caps["cloud_credentials_required"],
                "capabilities": caps["capabilities"],
            },
            indent=2,
        )
    )


def cmd_status() -> None:
    from packages.core.profiles import get_deployment_profile
    from packages.db.connection import pooled_connection
    from packages.db.migrate import verify_schema_compatible

    ok, detail = verify_schema_compatible()
    counts: dict[str, int] = {}
    if ok:
        with pooled_connection() as conn, conn.cursor() as cur:
            for tbl in ("documents", "chunks", "investigations", "audit_events"):
                cur.execute(f"SELECT count(*) FROM {tbl}")  # nosec B608 -- fixed table allowlist
                counts[tbl] = int(cur.fetchone()[0])
    print(
        json.dumps(
            {
                "profile": get_deployment_profile(),
                "schema_ok": ok,
                "schema_detail": detail,
                "table_counts": counts,
            },
            indent=2,
        )
    )


def cmd_migrate() -> None:
    from packages.db.migrate import migrate, verify_schema_compatible

    applied = migrate()
    ok, detail = verify_schema_compatible()
    print(json.dumps({"applied": applied, "schema_ok": ok, "schema_detail": detail}, indent=2))


def cmd_maintenance(apply: bool, checkpoint_days: int) -> None:
    from scripts.maintenance import run_maintenance

    print(json.dumps(run_maintenance(apply=apply, checkpoint_days=checkpoint_days), indent=2))


def cmd_checkpoint_verify(key_dir: Path, file_path: Path) -> None:
    from packages.core.local_ed25519 import LocalFileEd25519Provider
    from scripts.checkpoint_tool import verify_jsonl

    provider = LocalFileEd25519Provider(key_dir)
    total, invalid = verify_jsonl(provider, file_path)
    print(json.dumps({"total": total, "invalid": invalid, "valid": invalid == 0}, indent=2))
    if invalid > 0:
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="VERIDICT cross-platform local control runner")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check-env")
    sub.add_parser("status")
    sub.add_parser("migrate")
    pm = sub.add_parser("maintenance")
    pm.add_argument("--apply", action="store_true", default=False)
    pm.add_argument("--checkpoint-days", type=int, default=30)
    pc = sub.add_parser("checkpoint-verify")
    pc.add_argument("--key-dir", type=Path, default=Path(".veridict_keys"))
    pc.add_argument("--file", type=Path, required=True)

    args = parser.parse_args()
    if args.cmd == "check-env":
        cmd_check_env()
    elif args.cmd == "status":
        cmd_status()
    elif args.cmd == "migrate":
        cmd_migrate()
    elif args.cmd == "maintenance":
        cmd_maintenance(args.apply, args.checkpoint_days)
    elif args.cmd == "checkpoint-verify":
        cmd_checkpoint_verify(args.key_dir, args.file)


if __name__ == "__main__":
    main()
