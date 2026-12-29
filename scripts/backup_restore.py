"""Encrypted local PostgreSQL backup & restoration utility (OPS-03 / OPS-11 local profile).

Uses AES-256-GCM authenticated encryption (PyCA cryptography) and records SHA-256
integrity metadata + measured duration. Clearly labels backups as
SAME_MACHINE_LOCAL_ONLY (not independent off-host disaster recovery).

Usage:
    uv run python scripts/backup_restore.py encrypt --input plain.dump --output backup.enc
    uv run python scripts/backup_restore.py decrypt --input backup.enc --output restored.dump
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_NONCE_LEN = 12
_MAGIC = b"VDK1"


def _load_key() -> bytes:
    raw = os.getenv("VERIDICT_BACKUP_KEY_B64", "").strip()
    if not raw:
        raise RuntimeError(
            "VERIDICT_BACKUP_KEY_B64 is required (32-byte key, base64-encoded)."
        )
    key = base64.b64decode(raw.encode("ascii"))
    if len(key) != 32:
        raise ValueError("VERIDICT_BACKUP_KEY_B64 must decode to exactly 32 bytes (AES-256).")
    return key


def encrypt_file(input_path: Path, output_path: Path, key: bytes) -> dict:
    started = time.perf_counter()
    plaintext = input_path.read_bytes()
    nonce = os.urandom(_NONCE_LEN)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, _MAGIC)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(_MAGIC + nonce + ciphertext)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    return {
        "scope": "SAME_MACHINE_LOCAL_ONLY",
        "algorithm": "AES-256-GCM",
        "plaintext_sha256": hashlib.sha256(plaintext).hexdigest(),
        "plaintext_bytes": len(plaintext),
        "encrypted_bytes": len(_MAGIC) + _NONCE_LEN + len(ciphertext),
        "duration_ms": elapsed_ms,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def decrypt_file(input_path: Path, output_path: Path, key: bytes) -> dict:
    started = time.perf_counter()
    blob = input_path.read_bytes()
    if len(blob) < len(_MAGIC) + _NONCE_LEN + 16 or blob[:4] != _MAGIC:
        raise ValueError("Invalid encrypted backup format or magic header")
    nonce = blob[4 : 4 + _NONCE_LEN]
    ciphertext = blob[4 + _NONCE_LEN :]
    plaintext = AESGCM(key).decrypt(nonce, ciphertext, _MAGIC)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(plaintext)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    return {
        "scope": "SAME_MACHINE_LOCAL_ONLY",
        "algorithm": "AES-256-GCM",
        "restored_sha256": hashlib.sha256(plaintext).hexdigest(),
        "restored_bytes": len(plaintext),
        "duration_ms": elapsed_ms,
        "restored_at": datetime.now(timezone.utc).isoformat(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="AES-256-GCM local backup encrypt/decrypt")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("encrypt", "decrypt"):
        p = sub.add_parser(name)
        p.add_argument("--input", required=True, type=Path)
        p.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    key = _load_key()
    result = (
        encrypt_file(args.input, args.output, key)
        if args.cmd == "encrypt"
        else decrypt_file(args.input, args.output, key)
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
