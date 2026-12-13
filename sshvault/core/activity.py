"""Local activity log with an HMAC chain.

Each entry's MAC = HMAC-SHA256(log_key, previous MAC || entry fields). The log key is random and stored
DPAPI-protected for the current Windows user, so editing or deleting an entry in the middle of the log is
detected by `verify()`. Limitation: software running as the same Windows user can unprotect the key and
rewrite the whole chain, or truncate the newest entries. Never log passwords, keys or command output.
"""
from __future__ import annotations

import hmac
import json
import os
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

from . import crypto

EVENTS = {
    "connect": "Connected", "connect_failed": "Connection failed", "disconnect": "Disconnected",
    "unlock": "Vault unlocked", "unlock_failed": "Unlock failed", "lock": "Vault locked",
    "vault_created": "Vault created", "master_changed": "Master password changed",
    "server_added": "Server added", "server_updated": "Server updated", "server_deleted": "Server deleted",
    "backup": "Backup created", "restore": "Backup restored", "import": "Servers imported",
    "hostkey_trusted": "Host key trusted", "hostkey_mismatch": "Host key mismatch", "hostkey_removed": "Host key removed",
    "session_expired": "Session time limit reached", "session_revoked": "Disconnected on lock",
    "access_denied": "Access denied",
    "cli_access": "Terminal command used vault", "tunnel": "Tunnel", "settings": "Settings changed",
}


class ActivityLog:
    def __init__(self, conn: sqlite3.Connection, key_path: Path):
        self.conn = conn
        self._lock = threading.Lock()
        self.key = self._load_key(key_path)

    @staticmethod
    def _load_key(path: Path) -> bytes:
        try:
            return crypto.dpapi_unprotect(path.read_bytes(), b"sshvault-log")
        except OSError:
            key = os.urandom(32)
            try:
                path.write_bytes(crypto.dpapi_protect(key, b"sshvault-log"))
            except OSError:
                pass
            return key

    @staticmethod
    def _material(prev: bytes, ts: str, level: str, event: str, alias: str, detail: str) -> bytes:
        return prev + "\x1f".join((ts, level, event, alias, detail)).encode("utf-8")

    def add(self, event: str, alias: str = "", detail: str = "", level: str = "info") -> None:
        ts = datetime.now().isoformat(timespec="seconds")
        detail = detail[:500]
        with self._lock:
            row = self.conn.execute("SELECT mac FROM activity ORDER BY id DESC LIMIT 1").fetchone()
            prev = bytes(row[0]) if row and row[0] else b""
            mac = crypto.hmac_sha256(self.key, self._material(prev, ts, level, event, alias, detail))
            self.conn.execute("INSERT INTO activity(ts, level, event, alias, detail, mac) VALUES (?,?,?,?,?,?)",
                              (ts, level, event, alias, detail, mac))

    def entries(self, limit: int = 1000, query: str = "") -> list[dict]:
        sql = "SELECT id, ts, level, event, alias, detail FROM activity"
        args: tuple = ()
        if query:
            sql += " WHERE event LIKE ? OR alias LIKE ? OR detail LIKE ?"
            args = (f"%{query}%",) * 3
        sql += " ORDER BY id DESC LIMIT ?"
        rows = self.conn.execute(sql, args + (limit,)).fetchall()
        return [dict(r) | {"label": EVENTS.get(r["event"], r["event"])} for r in rows]

    def _verify_rows(self, consume=None) -> tuple[bool, int, int | None]:
        # Use one ordered cursor. Never re-read unverified rows for the export.
        prev = b""
        n = 0
        for r in self.conn.execute("SELECT id, ts, level, event, alias, detail, mac FROM activity ORDER BY id"):
            expect = crypto.hmac_sha256(self.key, self._material(prev, r["ts"], r["level"], r["event"], r["alias"],
                                                                 r["detail"]))
            if not isinstance(r["mac"], bytes) or not hmac.compare_digest(r["mac"], expect):
                return False, n, r["id"]
            if consume:
                consume(r)
            prev = expect
            n += 1
        return True, n, None

    def verify(self) -> tuple[bool, int, int | None]:
        """Returns (ok, entries_checked, first_bad_id)."""
        return self._verify_rows()

    def export_redacted(self, path: Path) -> int:
        """Write all verified events as JSON Lines. Each export gets unrelated server labels."""
        key = os.urandom(32)
        with self._lock:
            # Exclusive creation prevents clobbering a vault, an existing export or a symlink target.
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                    def write_event(row):
                        alias = row["alias"].casefold().encode("utf-8")
                        server = crypto.hmac_sha256(key, alias).hex()[:24] if alias else None
                        data = {
                            "time": datetime.fromisoformat(row["ts"]).isoformat(timespec="seconds"),
                            "level": row["level"] if row["level"] in ("info", "warning", "error") else "other",
                            "event": row["event"] if row["event"] in EVENTS else "other",
                            "server": server,
                        }
                        stream.write(json.dumps(data) + "\n")

                    ok, count, bad = self._verify_rows(write_event)
                    if not ok:
                        raise ValueError(f"Integrity check failed at event #{bad}.")
                    return count
            except BaseException:
                path.unlink(missing_ok=True)
                raise

    def clear(self) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM activity")
