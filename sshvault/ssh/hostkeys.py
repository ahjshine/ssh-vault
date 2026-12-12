"""Trusted host keys, stored in OpenSSH known_hosts format so the integrated client and ssh.exe
(aliases, external terminals) share one list.

Unknown host -> caller must ask the user to confirm the fingerprint.
Known host with a different key -> rejected unless the user explicitly replaces it.
"""
from __future__ import annotations

import base64
import hashlib
import threading
from dataclasses import dataclass
from pathlib import Path

import paramiko


def fingerprint(key: paramiko.PKey) -> str:
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")


def host_entry_name(host: str, port: int) -> str:
    return host if int(port) == 22 else f"[{host}]:{port}"


class HostKeyStoreError(Exception):
    """known_hosts exists but cannot be read: verification must fail closed, and it must not be overwritten."""


@dataclass
class HostKeyEntry:
    name: str
    key_type: str
    fingerprint: str


class HostKeyStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def _load(self) -> paramiko.HostKeys:
        hk = paramiko.HostKeys()
        if self.path.exists():
            try:      # malformed single lines are skipped by paramiko; a failure here means the file is unreadable
                hk.load(str(self.path))
            except (OSError, paramiko.SSHException, UnicodeDecodeError) as e:
                raise HostKeyStoreError(str(e) or e.__class__.__name__) from None
        return hk

    def check(self, host: str, port: int, key: paramiko.PKey) -> tuple[str, list[str]]:
        """Returns ('trusted'|'unknown'|'changed', [old fingerprints])."""
        with self._lock:
            hk = self._load()
        entries = hk.lookup(host_entry_name(host, port))
        if not entries:
            return "unknown", []
        known = entries.get(key.get_name())
        if known is not None and known.asbytes() == key.asbytes():
            return "trusted", []
        return "changed", [f"{t}  {fingerprint(k)}" for t, k in entries.items()]

    def trust(self, host: str, port: int, key: paramiko.PKey, replace: bool = False) -> None:
        name = host_entry_name(host, port)
        with self._lock:
            hk = self._load()
            if replace and name in hk:
                del hk[name]
            hk.add(name, key.get_name(), key)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            hk.save(str(self.path))

    def remove(self, name: str) -> bool:
        with self._lock:
            hk = self._load()
            if name not in hk:
                return False
            del hk[name]
            hk.save(str(self.path))
            return True

    def entries(self) -> list[HostKeyEntry]:
        """For display only: an unreadable file shows as empty here, while check()/trust() refuse to work."""
        with self._lock:
            try:
                hk = self._load()
            except HostKeyStoreError:
                return []
        out = []
        for name in hk.keys():
            for ktype, key in hk[name].items():
                out.append(HostKeyEntry(name, ktype, fingerprint(key)))
        return sorted(out, key=lambda e: e.name.lower())

    def text(self) -> str:
        return self.path.read_text(encoding="utf-8") if self.path.exists() else ""

    def merge_text(self, text: str) -> int:
        """Add entries from another known_hosts text without replacing existing hosts. Returns count added."""
        if not text.strip():
            return 0
        other = paramiko.HostKeys()
        for line in text.splitlines():
            e = paramiko.hostkeys.HostKeyEntry.from_line(line)
            if e is not None:
                for n in e.hostnames:
                    other.add(n, e.key.get_name(), e.key)
        added = 0
        with self._lock:
            hk = self._load()
            for name in other.keys():
                if name not in hk:
                    for t, k in other[name].items():
                        hk.add(name, t, k)
                        added += 1
            if added:
                hk.save(str(self.path))
        return added
