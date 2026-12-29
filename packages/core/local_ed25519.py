"""Local file-persisted Ed25519 checkpoint signing provider (P0-07 local profile).

SECURITY NOTICE:
- Stores private signing keys locally under restrictive permissions (0o600 where
  POSIX chmod is honored). This is suitable for LOCAL/SELF-HOSTED verification
  and tamper evidence against non-privileged actors — it is NOT equivalent to
  an HSM or independently controlled cloud WORM anchor.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


def _restrict_file_mode(path: Path) -> None:
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        # Windows NTFS permissions differ from POSIX bits.
        pass


def _canonical_checkpoint_bytes(sequence: int, record_hash: str, key_id: str) -> bytes:
    payload = {"sequence": sequence, "record_hash": record_hash, "key_id": key_id}
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


class LocalFileEd25519Provider:
    """File-backed Ed25519 keyring supporting rotation, historical verify, and revocation."""

    is_hsm_backed = False

    def __init__(self, key_dir: str | Path, *, initial_key_id: str = "local-ed25519-1") -> None:
        self.key_dir = Path(key_dir)
        self.key_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.key_dir / "keyring.json"
        self._lock = threading.Lock()
        with self._lock:
            if not self.manifest_path.exists():
                self._manifest: dict[str, Any] = {"active_key_id": None, "keys": {}}
                self._rotate_key_unlocked(initial_key_id)
            else:
                self._manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))

    def _save_manifest(self) -> None:
        tmp = self.manifest_path.with_name(f"keyring.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(self._manifest, indent=2, sort_keys=True), encoding="utf-8")
        _restrict_file_mode(tmp)
        os.replace(tmp, self.manifest_path)

    @property
    def active_key_id(self) -> str:
        kid = self._manifest.get("active_key_id")
        if not kid:
            raise RuntimeError("No active Ed25519 signing key")
        return str(kid)

    def _priv_path(self, key_id: str) -> Path:
        safe = "".join(ch for ch in key_id if ch.isalnum() or ch in "-_.")
        if safe != key_id or not safe:
            raise ValueError(f"Invalid key_id: {key_id!r}")
        return self.key_dir / f"{safe}.ed25519.key"

    def rotate_key(self, new_key_id: str) -> dict[str, Any]:
        with self._lock:
            return self._rotate_key_unlocked(new_key_id)

    def _rotate_key_unlocked(self, new_key_id: str) -> dict[str, Any]:
        if new_key_id in self._manifest["keys"]:
            raise ValueError(f"Key ID {new_key_id!r} already exists")
        old_id = self._manifest.get("active_key_id")
        if old_id and old_id in self._manifest["keys"]:
            self._manifest["keys"][old_id]["status"] = "RETIRED"

        priv = Ed25519PrivateKey.generate()
        priv_pem = priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        pub_pem = priv.public_key().public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        kp = self._priv_path(new_key_id)
        kp.write_bytes(priv_pem)
        _restrict_file_mode(kp)

        meta = {
            "key_id": new_key_id,
            "algorithm": "ed25519",
            "status": "ACTIVE",
            "is_hsm_backed": False,
            "public_key_pem": pub_pem.decode("ascii"),
            "public_key_sha256": hashlib.sha256(pub_pem).hexdigest(),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self._manifest["keys"][new_key_id] = meta
        self._manifest["active_key_id"] = new_key_id
        self._save_manifest()
        return meta

    def revoke_key(self, key_id: str) -> None:
        meta = self._manifest["keys"].get(key_id)
        if meta is None:
            raise KeyError(f"Unknown key_id: {key_id!r}")
        meta["status"] = "REVOKED"
        kp = self._priv_path(key_id)
        if kp.exists():
            kp.unlink()
        if self._manifest.get("active_key_id") == key_id:
            self._manifest["active_key_id"] = None
        self._save_manifest()

    def sign_checkpoint(self, *, sequence: int, record_hash: str) -> dict[str, Any]:
        kid = self.active_key_id
        meta = self._manifest["keys"][kid]
        if meta["status"] != "ACTIVE":
            raise PermissionError(f"Key {kid!r} is not ACTIVE")
        priv_pem = self._priv_path(kid).read_bytes()
        priv = serialization.load_pem_private_key(priv_pem, password=None)
        if not isinstance(priv, Ed25519PrivateKey):
            raise RuntimeError("Loaded key is not Ed25519")
        msg = _canonical_checkpoint_bytes(sequence, record_hash, kid)
        sig = priv.sign(msg)
        return {
            "sequence": sequence,
            "record_hash": record_hash,
            "key_id": kid,
            "algorithm": "ed25519",
            "is_hsm_backed": False,
            "signature_b64": base64.b64encode(sig).decode("ascii"),
            "signed_at": datetime.now(timezone.utc).isoformat(),
        }

    def verify_checkpoint(self, checkpoint: dict[str, Any]) -> bool:
        kid = str(checkpoint.get("key_id") or "")
        meta = self._manifest["keys"].get(kid)
        # Historical RETIRED keys remain valid; REVOKED or unknown keys fail.
        if meta is None or meta["status"] == "REVOKED":
            return False
        pub = serialization.load_pem_public_key(meta["public_key_pem"].encode("ascii"))
        if not isinstance(pub, Ed25519PublicKey):
            return False
        try:
            sig = base64.b64decode(str(checkpoint["signature_b64"]).encode("ascii"))
            msg = _canonical_checkpoint_bytes(
                int(checkpoint["sequence"]),
                str(checkpoint["record_hash"]),
                kid,
            )
            pub.verify(sig, msg)
            return True
        except (InvalidSignature, ValueError, KeyError, TypeError):
            return False

    def export_checkpoint_jsonl(self, checkpoint: dict[str, Any], export_path: str | Path) -> Path:
        target = Path(export_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(checkpoint, sort_keys=True, separators=(",", ":")) + "\n")
        _restrict_file_mode(target)
        return target
