"""Local Ed25519 audit checkpoint signing, rotation, export & verification CLI (P0-07).

Signs the current PostgreSQL `audit_chain_head` (or a supplied sequence/hash)
using `LocalFileEd25519Provider` and appends signed checkpoints to a JSONL file.

SECURITY NOTICE: Local Ed25519 signing detects tampering against non-privileged
actors and preserves historical key verification, but is NOT equivalent to an
HSM or independently controlled cloud Object Lock WORM anchor.

Usage:
    uv run python scripts/checkpoint_tool.py sign --key-dir .veridict_keys --export checkpoints.jsonl
    uv run python scripts/checkpoint_tool.py verify --key-dir .veridict_keys --file checkpoints.jsonl
    uv run python scripts/checkpoint_tool.py rotate --key-dir .veridict_keys --key-id local-ed25519-2
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from packages.core.local_ed25519 import LocalFileEd25519Provider


def _fetch_db_audit_head() -> tuple[int, str]:
    load_dotenv()
    from packages.db.connection import pooled_connection

    with pooled_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT last_sequence, last_hash FROM audit_chain_head WHERE id = 1")
        row = cur.fetchone()
    if not row:
        raise RuntimeError("No audit_chain_head row found (audit log is empty).")
    return int(row[0]), str(row[1])


def verify_jsonl(provider: LocalFileEd25519Provider, file_path: Path) -> tuple[int, int]:
    total = 0
    invalid = 0
    for line in file_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        total += 1
        cp = json.loads(line)
        if not provider.verify_checkpoint(cp):
            invalid += 1
    return total, invalid


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Ed25519 audit checkpoint CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sign = sub.add_parser("sign", help="Sign current audit chain head (or explicit sequence/hash)")
    p_sign.add_argument("--key-dir", type=Path, default=Path(".veridict_keys"))
    p_sign.add_argument("--export", type=Path, default=None)
    p_sign.add_argument("--sequence", type=int, default=None)
    p_sign.add_argument("--record-hash", type=str, default=None)

    p_ver = sub.add_parser("verify", help="Verify all signed checkpoints in a JSONL file")
    p_ver.add_argument("--key-dir", type=Path, default=Path(".veridict_keys"))
    p_ver.add_argument("--file", type=Path, required=True)

    p_rot = sub.add_parser("rotate", help="Rotate active Ed25519 signing key")
    p_rot.add_argument("--key-dir", type=Path, default=Path(".veridict_keys"))
    p_rot.add_argument("--key-id", type=str, required=True)

    args = parser.parse_args()
    provider = LocalFileEd25519Provider(args.key_dir)

    if args.cmd == "sign":
        if args.sequence is not None and args.record_hash:
            seq, rec_hash = args.sequence, args.record_hash
        else:
            seq, rec_hash = _fetch_db_audit_head()
        cp = provider.sign_checkpoint(sequence=seq, record_hash=rec_hash)
        if args.export is not None:
            provider.export_checkpoint_jsonl(cp, args.export)
        print(json.dumps(cp, indent=2))
    elif args.cmd == "verify":
        total, invalid = verify_jsonl(provider, args.file)
        print(json.dumps({"total": total, "invalid": invalid, "valid": invalid == 0}, indent=2))
        if invalid > 0:
            sys.exit(1)
    elif args.cmd == "rotate":
        meta = provider.rotate_key(args.key_id)
        print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
