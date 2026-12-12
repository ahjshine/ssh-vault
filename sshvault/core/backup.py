"""Backups.

Portable backup (.vault): JSON envelope; payload = servers (with secrets), tunnels, trusted host keys and
preferences, encrypted with AES-256-GCM under an Argon2id key from a backup password. The header is bound
into the GCM tag as AAD, so any change to header or ciphertext fails verification.

Automatic backup (.vaultdb): a consistent SQLite snapshot of vault.db. It is already encrypted with the
master password that was current when the snapshot was made.

Restore never deletes the current data first: a snapshot of vault.db is written to the backup folder,
then the import runs in a single transaction (rolled back on any error).
"""
from __future__ import annotations

import base64
import json
import os
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .. import __version__
from . import crypto
from .vault import Vault, VaultError, WrongPassword

FORMAT = "sshvault-backup"
LEGACY_FORMAT = "sshmgr-export"


@dataclass
class BackupContents:
    servers: list[dict]
    known_hosts: str
    settings: dict
    created: str
    app_version: str

    @property
    def aliases(self) -> list[str]:
        return [s["alias"] for s in self.servers]


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def create_portable(vault: Vault, password: str, known_hosts: str = "", settings: dict | None = None) -> bytes:
    if len(password) < 8:
        raise VaultError("Use at least 8 characters for the backup password.")
    payload = json.dumps({"servers": vault.export_records(), "known_hosts": known_hosts,
                          "settings": settings or {}}).encode()
    salt = os.urandom(16)
    params = dict(crypto.KDF_DEFAULTS)
    header = {"format": FORMAT, "version": 2, "app_version": __version__,
              "created": datetime.now().isoformat(timespec="seconds"),
              "count": len(json.loads(payload)["servers"]),
              "kdf": {"alg": "argon2id", "salt": _b64(salt), **params}, "cipher": "aes-256-gcm"}
    aad = json.dumps(header, sort_keys=True).encode()
    key = crypto.derive_key(password, salt, params)
    ct, nonce = crypto.encrypt(key, payload, aad)
    return json.dumps({**header, "nonce": _b64(nonce), "ciphertext": _b64(ct)}, indent=1).encode()


def read_header(data: bytes) -> dict:
    try:
        doc = json.loads(data)
    except ValueError:
        raise VaultError("This file is not an SSH Vault backup.") from None
    if doc.get("format") not in (FORMAT, LEGACY_FORMAT):
        raise VaultError("This file is not an SSH Vault backup.")
    return doc


def open_portable(data: bytes, password: str) -> BackupContents:
    """Decrypt and verify a .vault backup (or a 0.1 'sshmgr-export' file)."""
    doc = read_header(data)
    kdf = doc["kdf"]
    key = crypto.derive_key(password, base64.b64decode(kdf["salt"]), kdf)
    if doc["format"] == LEGACY_FORMAT:
        aad = b"sshmgr:export:v1"
    else:
        header = {k: v for k, v in doc.items() if k not in ("nonce", "ciphertext")}
        aad = json.dumps(header, sort_keys=True).encode()
    try:
        payload = json.loads(crypto.decrypt(key, base64.b64decode(doc["ciphertext"]), base64.b64decode(doc["nonce"]),
                                            aad))
    except crypto.InvalidTag:
        raise WrongPassword("Wrong backup password, or the file was modified or damaged.") from None
    servers = payload["servers"]
    if doc["format"] == LEGACY_FORMAT:   # 0.1 field names
        for s in servers:
            s["secret_b64"] = s.pop("secret")
    return BackupContents(servers=servers, known_hosts=payload.get("known_hosts", ""),
                          settings=payload.get("settings", {}), created=doc.get("created", ""),
                          app_version=doc.get("app_version", "0.1"))


def open_snapshot(path: Path, master: str) -> BackupContents:
    """Read an automatic .vaultdb snapshot with the master password it was made with."""
    tmp = Path(str(path) + ".reading")
    _sqlite_copy(path, tmp)
    try:
        v = Vault(tmp)
        try:
            v.unlock(master)
            return BackupContents(servers=v.export_records(), known_hosts="", settings={},
                                  created=datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds"),
                                  app_version="snapshot")
        finally:
            v.close()
    finally:
        for suffix in ("", "-wal", "-shm"):
            Path(str(tmp) + suffix).unlink(missing_ok=True)


def _sqlite_copy(src: Path, dst: Path) -> None:
    s = sqlite3.connect(src)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()


def snapshot(vault: Vault, backup_dir: Path, prefix: str = "auto") -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    dst = backup_dir / f"{prefix}-{datetime.now():%Y%m%d-%H%M%S}.vaultdb"
    d = sqlite3.connect(dst)
    try:
        with vault._lock:
            vault.conn.backup(d)
    finally:
        d.close()
    return dst


def prune(backup_dir: Path, keep: int, prefix: str = "auto") -> list[Path]:
    files = sorted(backup_dir.glob(f"{prefix}-*.vaultdb"), key=lambda p: p.stat().st_mtime, reverse=True)
    removed = []
    for p in files[keep:]:
        try:
            p.unlink()
            removed.append(p)
        except OSError:
            pass
    return removed


def auto_backup_due(schedule: str, last: float) -> bool:
    period = {"daily": 86400, "weekly": 7 * 86400}.get(schedule)
    return bool(period) and time.time() - last >= period


def restore(vault: Vault, contents: BackupContents, backup_dir: Path, mode: str = "skip") -> dict:
    """mode: skip | overwrite | rename (for aliases that already exist). Snapshot first, then one transaction."""
    safety = snapshot(vault, backup_dir, prefix="pre-restore")
    result = vault.import_records(contents.servers, on_conflict=mode)
    result["safety_snapshot"] = str(safety)
    return result
