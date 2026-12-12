"""Encrypted vault (envelope encryption over SQLite).

master password --Argon2id(salt, 64 MiB)--> KEK            (never stored)
KEK  --AES-256-GCM--> DEK (random 256-bit)                 (stored wrapped in meta)
DEK  --AES-256-GCM--> server secret, server extras         (unique 96-bit nonce per value)

Unencrypted metadata (needed for listing while locked and for the CLI's `sv list`): alias, name, host,
port, username, auth method, description, environment, tags, colour, favourite, options, timestamps,
tunnels and the activity log. Passwords, private keys, key passphrases, notes, post-login commands and
environment variables are encrypted.

The DEK lives only in this process while unlocked (a bytearray that `lock()` overwrites). Nothing that
would unlock the vault is ever written to disk.
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Callable

from . import crypto, db
from .models import (AUTH_KEY, Server, ServerOptions, ServerSecrets, Tunnel, ValidationError, validate_alias,
                     validate_private_key, validate_server, validate_tunnel)

SECRET_AAD = b"sshmgr:server-secret:v1"   # unchanged since 0.1 so old vaults stay readable
EXTRA_AAD = b"sshvault:server-extra:v2"
DEK_AAD = b"sshmgr:dek"
DEK_CHECK = b"sshmgr-dek-ok"
MIN_MASTER_LEN = 8


class VaultError(Exception):
    pass


class WrongPassword(VaultError):
    pass


class Locked(VaultError):
    pass


_SERVER_COLS = ("id, alias, server_name, host_ip, port, username, auth_type, key_filename, description, "
                "environment, tags, color, favorite, options, last_connected, connect_count, created_at, updated_at")


class Vault:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = db.connect(self.path)
        self.migrated = db.migrate(self.conn, self.path)
        self._dek: bytearray | None = None
        self._lock = threading.RLock()
        self._listeners: list[Callable[[bool], None]] = []

    def close(self):
        self.lock(notify=False)
        try:
            self.conn.close()
        except Exception:
            pass

    # --------------------------------------------------------------- meta
    def _meta(self, key: str) -> bytes | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        v = row[0]
        return v.encode() if isinstance(v, str) else bytes(v)

    def _meta_set(self, items: dict[str, bytes]):
        self.conn.executemany("INSERT INTO meta(key, value) VALUES(?, ?) "
                              "ON CONFLICT(key) DO UPDATE SET value = excluded.value", list(items.items()))

    def get_meta_json(self, key: str, default=None):
        raw = self._meta(key)
        return json.loads(raw) if raw else default

    def set_meta_json(self, key: str, value) -> None:
        self._meta_set({key: json.dumps(value).encode()})

    def is_initialized(self) -> bool:
        return self._meta("dek_wrapped") is not None

    # -------------------------------------------------------- lock state
    def on_lock_change(self, fn: Callable[[bool], None]) -> None:
        self._listeners.append(fn)

    @property
    def is_unlocked(self) -> bool:
        return self._dek is not None

    def _require(self) -> bytes:
        dek = self._dek
        if dek is None:
            raise Locked("The vault is locked.")
        return bytes(dek)

    def _set_dek(self, dek: bytes | None, notify: bool = True):
        with self._lock:
            crypto.wipe(self._dek)
            self._dek = bytearray(dek) if dek is not None else None
        if notify:
            for fn in list(self._listeners):
                fn(self._dek is not None)

    def initialize(self, master: str) -> None:
        if self.is_initialized():
            raise VaultError("The vault already exists.")
        _check_master(master)
        dek = crypto.new_key()
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                self._wrap_dek(master, dek)
                ct, nonce = crypto.encrypt(dek, DEK_CHECK)
                self._meta_set({"dek_check": ct, "dek_check_nonce": nonce, "version": b"2"})
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        self._set_dek(dek)

    def _wrap_dek(self, master: str, dek: bytes, params: dict | None = None):
        salt = os.urandom(16)
        params = dict(params or crypto.KDF_DEFAULTS)
        kek = crypto.derive_key(master, salt, params)
        wrapped, nonce = crypto.encrypt(kek, dek, DEK_AAD)
        self._meta_set({"kdf_salt": salt, "kdf_params": json.dumps(params).encode(),
                        "dek_wrapped": wrapped, "dek_nonce": nonce})

    def _unwrap(self, master: str) -> bytes:
        if not self.is_initialized():
            raise VaultError("No vault has been created yet.")
        kek = crypto.derive_key(master, self._meta("kdf_salt"), json.loads(self._meta("kdf_params")))
        try:
            return crypto.decrypt(kek, self._meta("dek_wrapped"), self._meta("dek_nonce"), DEK_AAD)
        except crypto.InvalidTag:
            raise WrongPassword("That master password is not correct.") from None

    def unlock(self, master: str) -> None:
        self._set_dek(self._unwrap(master))

    def verify_master(self, master: str) -> bool:
        try:
            self._unwrap(master)
            return True
        except WrongPassword:
            return False

    def lock(self, notify: bool = True) -> None:
        if self._dek is not None:
            self._set_dek(None, notify)

    def kdf_profile(self) -> str:
        """'standard', 'high' or 'custom' for the parameters currently protecting the vault."""
        raw = self._meta("kdf_params")
        params = json.loads(raw) if raw else {}
        for name, p in crypto.KDF_PROFILES.items():
            if params == p:
                return name
        return "custom"

    def change_master(self, old: str, new: str, rotate_key: bool = True, kdf_profile: str | None = None) -> dict:
        """Change the master password in one transaction.

        rotate_key: generate a new data key and re-encrypt every stored secret with it, so copies of the vault
        made before the change (snapshots, stolen files) cannot be combined with the old password to read the
        current secrets. Without rotation only the wrapped data key changes.
        kdf_profile: 'standard' | 'high' (None keeps the current parameters when they are a known profile).
        Returns a summary. Nothing is changed if anything fails.
        """
        _check_master(new)
        if new == old:
            raise ValidationError("Choose a password different from the current one.")
        profile = kdf_profile or (self.kdf_profile() if self.kdf_profile() != "custom" else "standard")
        if profile not in crypto.KDF_PROFILES:
            raise ValidationError(f"Unknown key-derivation profile '{profile}'.")
        params = crypto.KDF_PROFILES[profile]
        old_dek = self._unwrap(old)                      # raises WrongPassword
        new_dek = crypto.new_key() if rotate_key else old_dek
        count = 0
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                if rotate_key:
                    rows = self.conn.execute("SELECT id, encrypted_secret, iv_nonce, extra_ct, extra_nonce "
                                             "FROM servers").fetchall()
                    for r in rows:
                        try:
                            secret = crypto.decrypt(old_dek, bytes(r["encrypted_secret"]), bytes(r["iv_nonce"]),
                                                    SECRET_AAD)
                            extra = (crypto.decrypt(old_dek, bytes(r["extra_ct"]), bytes(r["extra_nonce"]), EXTRA_AAD)
                                     if r["extra_ct"] is not None else None)
                        except crypto.InvalidTag:
                            raise VaultError("A stored secret failed its integrity check; nothing was changed. "
                                             "Restore a backup before changing the password.") from None
                        ct, nonce = crypto.encrypt(new_dek, secret, SECRET_AAD)
                        ect = enonce = None
                        if extra is not None:
                            ect, enonce = crypto.encrypt(new_dek, extra, EXTRA_AAD)
                        self.conn.execute("UPDATE servers SET encrypted_secret=?, iv_nonce=?, extra_ct=?, "
                                          "extra_nonce=? WHERE id=?", (ct, nonce, ect, enonce, r["id"]))
                        count += 1
                    chk, chk_nonce = crypto.encrypt(new_dek, DEK_CHECK)
                    self._meta_set({"dek_check": chk, "dek_check_nonce": chk_nonce})
                self._wrap_dek(new, new_dek, params)
                # Self-check before committing: the new password must open the new key, which must open everything.
                if self._unwrap(new) != new_dek:
                    raise VaultError("Verification of the new password failed; nothing was changed.")
                for r in self.conn.execute("SELECT encrypted_secret, iv_nonce, extra_ct, extra_nonce FROM servers"):
                    crypto.decrypt(new_dek, bytes(r["encrypted_secret"]), bytes(r["iv_nonce"]), SECRET_AAD)
                    if r["extra_ct"] is not None:
                        crypto.decrypt(new_dek, bytes(r["extra_ct"]), bytes(r["extra_nonce"]), EXTRA_AAD)
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            # Push the old ciphertext out of the write-ahead log (secure_delete already overwrites freed pages).
            try:
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass
        if rotate_key and self._dek is not None:
            self._set_dek(new_dek, notify=False)
        return {"rotated": rotate_key, "secrets": count, "profile": profile}

    # ------------------------------------------------------------ servers
    @staticmethod
    def _row(r) -> Server:
        return Server(id=r["id"], alias=r["alias"], name=r["server_name"], host=r["host_ip"], port=r["port"],
                      username=r["username"], auth_type=r["auth_type"], key_filename=r["key_filename"],
                      description=r["description"], environment=r["environment"], tags=json.loads(r["tags"] or "[]"),
                      color=r["color"], favorite=bool(r["favorite"]),
                      options=ServerOptions.from_dict(json.loads(r["options"] or "{}")),
                      last_connected=r["last_connected"], connect_count=r["connect_count"],
                      created_at=r["created_at"] or "", updated_at=r["updated_at"] or "")

    def list_servers(self) -> list[Server]:
        with self._lock:
            rows = self.conn.execute(f"SELECT {_SERVER_COLS} FROM servers ORDER BY server_name COLLATE NOCASE").fetchall()
        return [self._row(r) for r in rows]

    def get(self, alias: str) -> Server | None:
        with self._lock:
            r = self.conn.execute(f"SELECT {_SERVER_COLS} FROM servers WHERE alias = ?", (alias,)).fetchone()
        return self._row(r) if r else None

    def get_by_id(self, sid: int) -> Server | None:
        with self._lock:
            r = self.conn.execute(f"SELECT {_SERVER_COLS} FROM servers WHERE id = ?", (sid,)).fetchone()
        return self._row(r) if r else None

    def alias_taken(self, alias: str, exclude_id: int | None = None) -> bool:
        r = self.conn.execute("SELECT id FROM servers WHERE alias = ?", (alias,)).fetchone()
        return r is not None and r["id"] != exclude_id

    def unique_alias(self, base: str) -> str:
        base = base[:58]
        if not self.alias_taken(base):
            return base
        n = 2
        while self.alias_taken(f"{base}-{n}"):
            n += 1
        return f"{base}-{n}"

    def _encrypt_secrets(self, dek: bytes, s: Server, sec: ServerSecrets) -> tuple:
        if s.auth_type == AUTH_KEY:
            if not sec.secret:
                raise ValidationError("Choose a private key file.")
            validate_private_key(sec.secret)
        if s.auth_type == "PASSWORD" and not sec.secret:
            raise ValidationError("Enter the server password.")
        ct, nonce = crypto.encrypt(dek, sec.secret or b"", SECRET_AAD)
        ect, enonce = crypto.encrypt(dek, json.dumps(sec.extra_dict()).encode(), EXTRA_AAD)
        return ct, nonce, ect, enonce

    def add_server(self, s: Server, sec: ServerSecrets) -> Server:
        dek = self._require()
        s = validate_server(s)
        with self._lock:
            if self.alias_taken(s.alias):
                raise ValidationError(f"The command '{s.alias}' is already used by another server.")
            ct, nonce, ect, enonce = self._encrypt_secrets(dek, s, sec)
            cur = self.conn.execute(
                "INSERT INTO servers(alias, server_name, host_ip, port, username, auth_type, encrypted_secret, iv_nonce,"
                " key_filename, extra_ct, extra_nonce, description, environment, tags, color, favorite, options)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (s.alias, s.name, s.host, s.port, s.username, s.auth_type, ct, nonce,
                 s.key_filename if s.auth_type == AUTH_KEY else None, ect, enonce, s.description, s.environment,
                 json.dumps(s.tags), s.color, int(s.favorite), json.dumps(s.options.to_dict())))
            return self.get_by_id(cur.lastrowid)

    def update_server(self, s: Server, sec: ServerSecrets | None = None) -> Server:
        """Save metadata. If `sec` is None the stored secrets are kept (the auth method must not change)."""
        dek = self._require()
        if s.id is None:
            raise VaultError("Server has no id.")
        s = validate_server(s)
        with self._lock:
            cur = self.get_by_id(s.id)
            if cur is None:
                raise VaultError("This server no longer exists.")
            if self.alias_taken(s.alias, exclude_id=s.id):
                raise ValidationError(f"The command '{s.alias}' is already used by another server.")
            if sec is None and cur.auth_type != s.auth_type:
                raise ValidationError("Changing the sign-in method needs the new password or key.")
            sets = ("alias=?, server_name=?, host_ip=?, port=?, username=?, auth_type=?, description=?, environment=?,"
                    " tags=?, color=?, favorite=?, options=?, updated_at=CURRENT_TIMESTAMP")
            args: list = [s.alias, s.name, s.host, s.port, s.username, s.auth_type, s.description, s.environment,
                          json.dumps(s.tags), s.color, int(s.favorite), json.dumps(s.options.to_dict())]
            if sec is not None:
                ct, nonce, ect, enonce = self._encrypt_secrets(dek, s, sec)
                sets += ", encrypted_secret=?, iv_nonce=?, extra_ct=?, extra_nonce=?, key_filename=?"
                args += [ct, nonce, ect, enonce, s.key_filename if s.auth_type == AUTH_KEY else None]
            args.append(s.id)
            self.conn.execute(f"UPDATE servers SET {sets} WHERE id = ?", args)
            return self.get_by_id(s.id)

    def set_favorite(self, sid: int, fav: bool) -> None:
        with self._lock:
            self.conn.execute("UPDATE servers SET favorite=? WHERE id=?", (int(fav), sid))

    def record_connection(self, sid: int) -> None:
        with self._lock:
            self.conn.execute("UPDATE servers SET last_connected=datetime('now','localtime'), "
                              "connect_count=connect_count+1 WHERE id=?", (sid,))

    def delete_servers(self, ids: list[int]) -> int:
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                n = sum(self.conn.execute("DELETE FROM servers WHERE id=?", (i,)).rowcount for i in ids)
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        return n

    def duplicate(self, sid: int) -> Server:
        src = self.get_by_id(sid)
        if src is None:
            raise VaultError("This server no longer exists.")
        sec = self.get_secrets(sid)
        src.id = None
        src.alias = self.unique_alias(f"{src.alias}-copy")
        src.name = f"{src.name} (copy)"
        src.favorite = False
        return self.add_server(src, sec)

    def get_secrets(self, sid: int) -> ServerSecrets:
        dek = self._require()
        with self._lock:
            r = self.conn.execute("SELECT encrypted_secret, iv_nonce, extra_ct, extra_nonce FROM servers WHERE id=?",
                                  (sid,)).fetchone()
        if r is None:
            raise VaultError("This server no longer exists.")
        try:
            secret = crypto.decrypt(dek, bytes(r["encrypted_secret"]), bytes(r["iv_nonce"]), SECRET_AAD)
            extra = {}
            if r["extra_ct"] is not None:
                extra = json.loads(crypto.decrypt(dek, bytes(r["extra_ct"]), bytes(r["extra_nonce"]), EXTRA_AAD))
        except crypto.InvalidTag:
            raise VaultError("Stored secrets for this server failed the integrity check "
                             "(the vault file was modified or is damaged).") from None
        return ServerSecrets(secret=secret, key_passphrase=extra.get("key_passphrase", ""),
                             notes=extra.get("notes", ""), post_login=extra.get("post_login", ""),
                             env=dict(extra.get("env") or {}))

    def rename_check(self, alias: str, exclude_id: int | None = None) -> str:
        alias = validate_alias(alias)
        if self.alias_taken(alias, exclude_id):
            raise ValidationError(f"The command '{alias}' is already used by another server.")
        return alias

    # ------------------------------------------------------------- tunnels
    def list_tunnels(self, server_id: int | None = None) -> list[Tunnel]:
        sql = "SELECT * FROM tunnels" + (" WHERE server_id=?" if server_id is not None else "") + " ORDER BY id"
        with self._lock:
            rows = self.conn.execute(sql, (server_id,) if server_id is not None else ()).fetchall()
        return [Tunnel(id=r["id"], server_id=r["server_id"], name=r["name"], kind=r["kind"], bind_host=r["bind_host"],
                       bind_port=r["bind_port"], dest_host=r["dest_host"], dest_port=r["dest_port"],
                       auto_start=bool(r["auto_start"])) for r in rows]

    def save_tunnel(self, t: Tunnel) -> Tunnel:
        t = validate_tunnel(t)
        with self._lock:
            if t.id is None:
                cur = self.conn.execute(
                    "INSERT INTO tunnels(server_id,name,kind,bind_host,bind_port,dest_host,dest_port,auto_start)"
                    " VALUES (?,?,?,?,?,?,?,?)", (t.server_id, t.name, t.kind, t.bind_host, t.bind_port, t.dest_host,
                                                 t.dest_port, int(t.auto_start)))
                t.id = cur.lastrowid
            else:
                self.conn.execute("UPDATE tunnels SET server_id=?,name=?,kind=?,bind_host=?,bind_port=?,dest_host=?,"
                                  "dest_port=?,auto_start=? WHERE id=?",
                                  (t.server_id, t.name, t.kind, t.bind_host, t.bind_port, t.dest_host, t.dest_port,
                                   int(t.auto_start), t.id))
        return t

    def delete_tunnel(self, tid: int) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM tunnels WHERE id=?", (tid,))

    # ------------------------------------------------- bulk export / import
    def export_records(self) -> list[dict]:
        """Everything needed to rebuild the servers elsewhere, secrets included (vault must be unlocked)."""
        self._require()
        out = []
        tunnels = self.list_tunnels()
        for s in self.list_servers():
            sec = self.get_secrets(s.id)
            out.append(record_from(s, sec, [t for t in tunnels if t.server_id == s.id]))
        return out

    def import_records(self, records: list[dict], on_conflict: str = "skip") -> dict:
        """on_conflict: skip | overwrite | rename. Runs in one transaction; nothing is saved on error."""
        self._require()
        res = {"added": [], "updated": [], "skipped": [], "renamed": []}
        with self._lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                for rec in records:
                    s, sec, tunnels = server_from_record(rec)
                    existing = self.get(s.alias)
                    if existing is not None:
                        if on_conflict == "skip":
                            res["skipped"].append(s.alias)
                            continue
                        if on_conflict == "overwrite":
                            s.id = existing.id
                            saved = self.update_server(s, sec)
                            for t in self.list_tunnels(saved.id):
                                self.delete_tunnel(t.id)
                            res["updated"].append(s.alias)
                        else:
                            old = s.alias
                            s.alias = self.unique_alias(s.alias)
                            saved = self.add_server(s, sec)
                            res["renamed"].append(f"{old} → {s.alias}")
                    else:
                        saved = self.add_server(s, sec)
                        res["added"].append(s.alias)
                    for t in tunnels:
                        t.id, t.server_id = None, saved.id
                        self.save_tunnel(t)
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
        return res


def _check_master(pw: str):
    if len(pw) < MIN_MASTER_LEN:
        raise ValidationError(f"Use at least {MIN_MASTER_LEN} characters for the master password.")


def record_from(s: Server, sec: ServerSecrets, tunnels: list[Tunnel]) -> dict:
    import base64
    return {
        "alias": s.alias, "name": s.name, "host": s.host, "port": s.port, "username": s.username,
        "auth_type": s.auth_type, "key_filename": s.key_filename, "description": s.description,
        "environment": s.environment, "tags": s.tags, "color": s.color, "favorite": s.favorite,
        "options": s.options.to_dict(), "secret_b64": base64.b64encode(sec.secret).decode(),
        "extra": sec.extra_dict(),
        "tunnels": [{"name": t.name, "kind": t.kind, "bind_host": t.bind_host, "bind_port": t.bind_port,
                     "dest_host": t.dest_host, "dest_port": t.dest_port, "auto_start": t.auto_start} for t in tunnels],
    }


def server_from_record(rec: dict) -> tuple[Server, ServerSecrets, list[Tunnel]]:
    import base64
    auth = rec.get("auth_type", "PASSWORD")
    auth = "KEY" if auth == "PEM" else auth
    s = Server(alias=rec["alias"], name=rec.get("name") or rec.get("server_name") or rec["alias"],
               host=rec.get("host") or rec.get("host_ip", ""), port=int(rec.get("port") or 22),
               username=rec.get("username", ""), auth_type=auth,
               key_filename=rec.get("key_filename") or rec.get("pem_filename"),
               description=rec.get("description", ""), environment=rec.get("environment", ""),
               tags=list(rec.get("tags") or []), color=rec.get("color", ""), favorite=bool(rec.get("favorite")),
               options=ServerOptions.from_dict(rec.get("options")))
    raw = rec.get("secret_b64", rec.get("secret", ""))
    secret = base64.b64decode(raw) if isinstance(raw, str) else bytes(raw or b"")
    ex = rec.get("extra") or {}
    sec = ServerSecrets(secret=secret, key_passphrase=ex.get("key_passphrase", ""), notes=ex.get("notes", ""),
                        post_login=ex.get("post_login", ""), env=dict(ex.get("env") or {}))
    tunnels = [Tunnel(server_id=0, name=t.get("name", ""), kind=t["kind"], bind_host=t.get("bind_host", "127.0.0.1"),
                      bind_port=int(t["bind_port"]), dest_host=t.get("dest_host", ""), dest_port=int(t.get("dest_port") or 0),
                      auto_start=bool(t.get("auto_start"))) for t in rec.get("tunnels") or []]
    for t in tunnels:       # an imported file cannot open a network-reachable listener without the user's approval
        if t.exposes_network:
            t.auto_start = False
    return s, sec, tunnels
