"""Local Ed25519 audit checkpoint signing, rotation, export & verification CLI (P0-07).

Signs the current verified PostgreSQL `audit_chain_head` (or supplied sequence/hash)
using `LocalFileEd25519Provider` and appends signed checkpoints to a JSONL file.
Refuses to sign invalid audit chains, rejects empty verification files, and validates
sequence ordering, duplicate-sequence conflicts, and optional trusted anchor checks.

SECURITY NOTICE: Local Ed25519 signing detects tampering against non-privileged
actors and preserves historical key verification, but is NOT equivalent to an
HSM or independently controlled cloud Object Lock WORM anchor.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from packages.core.local_ed25519 import LocalFileEd25519Provider


def _fetch_verified_db_audit_head() -> tuple[int, str]:
    load_dotenv()
    from packages.db.connection import pooled_connection
    from packages.db.control_plane import PostgresControlPlaneStore

    store = PostgresControlPlaneStore()
    verdict = store.verify_audit_chain()
    if not verdict.valid:
        raise RuntimeError(
            f"Refusing to sign invalid audit chain (first failing sequence: {verdict.first_failing_sequence})"
        )
    with pooled_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT last_sequence, last_hash FROM audit_chain_head WHERE id = 1")
        row = cur.fetchone()
    if not row:
        raise RuntimeError("No audit_chain_head row found (audit log is empty).")
    return int(row[0]), str(row[1])


def verify_jsonl(
    provider: LocalFileEd25519Provider,
    file_path: Path,
    *,
    trusted_sequence: int | None = None,
    trusted_hash: str | None = None,
) -> dict[str, Any]:
    lines = [ln for ln in file_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    if not lines:
        return {
            "total": 0,
            "invalid": 0,
            "valid": False,
            "error": "Checkpoint file is empty",
        }

    invalid = 0
    errors: list[str] = []
    seen_seq: dict[int, str] = {}
    prev_seq = -1
    anchor_matched = trusted_sequence is None

    for idx, line in enumerate(lines, start=1):
        try:
            cp = json.loads(line)
        except ValueError:
            invalid += 1
            errors.append(f"line {idx}: invalid JSON")
            continue
        if not provider.verify_checkpoint(cp):
            invalid += 1
            errors.append(f"line {idx}: invalid signature or revoked/unknown key")
            continue
        seq = int(cp["sequence"])
        rec_hash = str(cp["record_hash"])
        if seq < prev_seq:
            invalid += 1
            errors.append(f"line {idx}: out-of-order sequence {seq} < {prev_seq}")
        prev_seq = max(prev_seq, seq)
        if seq in seen_seq and seen_seq[seq] != rec_hash:
            invalid += 1
            errors.append(f"line {idx}: conflicting hash for duplicate sequence {seq}")
        seen_seq[seq] = rec_hash
        if trusted_sequence is not None and seq == trusted_sequence:
            if trusted_hash is None or rec_hash == trusted_hash:
                anchor_matched = True
            else:
                invalid += 1
                errors.append(f"line {idx}: anchor hash mismatch at sequence {seq}")

    if trusted_sequence is not None and not anchor_matched:
        invalid += 1
        errors.append(f"missing trusted anchor checkpoint sequence {trusted_sequence}")

    return {
        "total": len(lines),
        "invalid": invalid,
        "max_sequence": prev_seq if prev_seq >= 0 else None,
        "valid": invalid == 0,
        "errors": errors,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Ed25519 audit checkpoint CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sign = sub.add_parser("sign-db", help="Sign verified PostgreSQL audit chain head")
    p_sign.add_argument("--key-dir", type=Path, default=Path(".veridict_keys"))
    p_sign.add_argument("--export", type=Path, default=None)

    p_off = sub.add_parser("sign-offline", help="Sign an offline-supplied sequence/hash (marked unverified)")
    p_off.add_argument("--key-dir", type=Path, default=Path(".veridict_keys"))
    p_off.add_argument("--export", type=Path, default=None)
    p_off.add_argument("--sequence", type=int, required=True)
    p_off.add_argument("--record-hash", type=str, required=True)

    p_alias = sub.add_parser("sign", help="Alias for sign-db (verified PostgreSQL audit chain head)")
    p_alias.add_argument("--key-dir", type=Path, default=Path(".veridict_keys"))
    p_alias.add_argument("--export", type=Path, default=None)

    p_ver = sub.add_parser("verify", help="Verify signed checkpoints in a JSONL file")
    p_ver.add_argument("--key-dir", type=Path, default=Path(".veridict_keys"))
    p_ver.add_argument("--file", type=Path, required=True)
    p_ver.add_argument("--trusted-sequence", type=int, default=None)
    p_ver.add_argument("--trusted-hash", type=str, default=None)

    p_rot = sub.add_parser("rotate", help="Rotate active Ed25519 signing key")
    p_rot.add_argument("--key-dir", type=Path, default=Path(".veridict_keys"))
    p_rot.add_argument("--key-id", type=str, required=True)

    args = parser.parse_args()
    provider = LocalFileEd25519Provider(args.key_dir)

    if args.cmd in {"sign", "sign-db"}:
        seq, rec_hash = _fetch_verified_db_audit_head()
        cp = {**provider.sign_checkpoint(sequence=seq, record_hash=rec_hash), "source": "verified_db_ledger"}
        if args.export is not None:
            provider.export_checkpoint_jsonl(cp, args.export)
        print(json.dumps(cp, indent=2))
    elif args.cmd == "sign-offline":
        cp = {
            **provider.sign_checkpoint(sequence=args.sequence, record_hash=args.record_hash),
            "source": "offline_unverified_input",
        }
        if args.export is not None:
            provider.export_checkpoint_jsonl(cp, args.export)
        print(json.dumps(cp, indent=2))
    elif args.cmd == "verify":
        report = verify_jsonl(
            provider,
            args.file,
            trusted_sequence=args.trusted_sequence,
            trusted_hash=args.trusted_hash,
        )
        print(json.dumps(report, indent=2))
        if not report["valid"]:
            sys.exit(1)
    elif args.cmd == "rotate":
        meta = provider.rotate_key(args.key_id)
        print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
