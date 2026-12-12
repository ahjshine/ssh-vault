"""SQLite connection and schema migrations.

Schema history
--------------
1  SSH Manager 0.1: meta + servers(auth_type PASSWORD|PEM)
2  SSH Vault 2.0: servers gain organisation fields, encrypted extras and options; auth KEY|AGENT|INTERACTIVE;
   new tables tunnels and activity.

Rules: every migration runs in one transaction; before migrating an existing file a byte copy is kept as
vault.db.pre-v<N>.bak. A database newer than this build is refused instead of being modified.
"""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alias TEXT UNIQUE NOT NULL COLLATE NOCASE,
    server_name TEXT NOT NULL,
    host_ip TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 22,
    username TEXT NOT NULL,
    auth_type TEXT NOT NULL CHECK (auth_type IN ('PASSWORD', 'PEM')),
    encrypted_secret BLOB NOT NULL,
    iv_nonce BLOB NOT NULL,
    pem_filename TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
"""

MIGRATION_2 = """
CREATE TABLE servers_v2 (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alias TEXT UNIQUE NOT NULL COLLATE NOCASE,
    server_name TEXT NOT NULL,
    host_ip TEXT NOT NULL,
    port INTEGER NOT NULL DEFAULT 22,
    username TEXT NOT NULL DEFAULT '',
    auth_type TEXT NOT NULL CHECK (auth_type IN ('PASSWORD', 'KEY', 'AGENT', 'INTERACTIVE')),
    encrypted_secret BLOB NOT NULL,
    iv_nonce BLOB NOT NULL,
    key_filename TEXT,
    extra_ct BLOB,
    extra_nonce BLOB,
    description TEXT NOT NULL DEFAULT '',
    environment TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    color TEXT NOT NULL DEFAULT '',
    favorite INTEGER NOT NULL DEFAULT 0,
    options TEXT NOT NULL DEFAULT '{}',
    last_connected DATETIME,
    connect_count INTEGER NOT NULL DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
INSERT INTO servers_v2 (id, alias, server_name, host_ip, port, username, auth_type, encrypted_secret, iv_nonce,
                        key_filename, created_at, updated_at)
    SELECT id, alias, server_name, host_ip, port, username,
           CASE auth_type WHEN 'PEM' THEN 'KEY' ELSE auth_type END,
           encrypted_secret, iv_nonce, pem_filename, created_at, updated_at
    FROM servers;
DROP TABLE servers;
ALTER TABLE servers_v2 RENAME TO servers;
CREATE TABLE tunnels (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    server_id INTEGER NOT NULL REFERENCES servers(id) ON DELETE CASCADE,
    name TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL CHECK (kind IN ('L', 'R', 'D')),
    bind_host TEXT NOT NULL DEFAULT '127.0.0.1',
    bind_port INTEGER NOT NULL,
    dest_host TEXT NOT NULL DEFAULT '',
    dest_port INTEGER NOT NULL DEFAULT 0,
    auto_start INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    level TEXT NOT NULL,
    event TEXT NOT NULL,
    alias TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    mac BLOB
);
"""

MIGRATIONS = {2: MIGRATION_2}
LATEST = max(MIGRATIONS)


class SchemaError(Exception):
    pass


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10000")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA secure_delete = ON")
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    has_meta = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
    if not has_meta:
        return 0
    row = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    if row is not None:
        return int(bytes(row[0]) if not isinstance(row[0], str) else row[0])
    has_servers = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='servers'").fetchone()
    return 1 if has_servers else 0


def migrate(conn: sqlite3.Connection, path: Path | None = None) -> list[int]:
    """Bring the database to LATEST. Returns the versions applied."""
    current = schema_version(conn)
    if current > LATEST:
        raise SchemaError(f"This vault was created by a newer SSH Vault (schema {current}). Update the app.")
    applied: list[int] = []
    if current == 0:
        conn.executescript(SCHEMA_V1)
        _set_version(conn, 1)
        current = 1
        fresh = True
    else:
        fresh = False
    for v in range(current + 1, LATEST + 1):
        if not fresh and path is not None and path.exists():
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            shutil.copy2(path, path.with_name(f"{path.name}.pre-v{v}.bak"))
        conn.execute("PRAGMA foreign_keys = OFF")
        try:
            conn.execute("BEGIN IMMEDIATE")
            for stmt in _split(MIGRATIONS[v]):
                conn.execute(stmt)
            _set_version(conn, v)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.execute("PRAGMA foreign_keys = ON")
        applied.append(v)
    return [] if fresh else applied


def _set_version(conn: sqlite3.Connection, v: int) -> None:
    conn.execute("INSERT INTO meta(key, value) VALUES('schema_version', ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (str(v).encode(),))


def _split(script: str) -> list[str]:
    return [s.strip() for s in script.split(";") if s.strip()]
