"""Vault, migration, settings, activity log, backup and importer tests."""
import base64
import json
import sqlite3

import pytest
from conftest import MASTER

from sshvault.core import backup, importers
from sshvault.core.models import Server, ServerSecrets, Tunnel, ValidationError
from sshvault.core.settings import Settings
from sshvault.core.vault import Locked, Vault, WrongPassword


def mk(alias="web", auth="PASSWORD", **kw):
    return Server(alias=alias, name=kw.pop("name", alias.title()), host=kw.pop("host", "10.0.0.1"),
                  username="root", auth_type=auth, **kw)


def test_create_lock_unlock_wrong_password(ctx):
    v = ctx.vault
    assert v.is_unlocked
    v.lock()
    assert not v.is_unlocked
    with pytest.raises(WrongPassword):
        v.unlock("not the password")
    with pytest.raises(Locked):
        v.add_server(mk(), ServerSecrets(secret=b"pw"))
    v.unlock(MASTER)
    assert v.is_unlocked


def test_lock_wipes_key_buffer(ctx):
    buf = ctx.vault._dek
    ctx.vault.lock()
    assert buf is not None and all(b == 0 for b in buf)


def test_master_password_change(ctx):
    ctx.vault.add_server(mk(), ServerSecrets(secret=b"pw1"))
    ctx.vault.change_master(MASTER, "another long password")
    ctx.vault.lock()
    with pytest.raises(WrongPassword):
        ctx.vault.unlock(MASTER)
    ctx.vault.unlock("another long password")
    assert ctx.vault.get_secrets(ctx.vault.get("web").id).secret == b"pw1"


def test_crud_duplicate_alias_validation(ctx):
    v = ctx.vault
    s = v.add_server(mk(tags=["b", "a", "a"], environment="Production"), ServerSecrets(secret=b"pw", notes="n"))
    assert s.tags == ["a", "b"] and s.is_production
    with pytest.raises(ValidationError):
        v.add_server(mk(alias="WEB"), ServerSecrets(secret=b"x"))      # case-insensitive duplicate
    for bad in ("bad alias", "ssh", "-x", "a" * 65):
        with pytest.raises(ValidationError):
            v.add_server(mk(alias=bad), ServerSecrets(secret=b"x"))
    with pytest.raises(ValidationError):
        v.add_server(mk(alias="k", auth="KEY"), ServerSecrets(secret=b"not a key"))
    d = v.duplicate(s.id)
    assert d.alias == "web-copy" and v.get_secrets(d.id).notes == "n"
    s.port = 2222
    s.alias = "web2"
    v.update_server(s)                    # keeps secrets
    assert v.get("web2").port == 2222 and v.get_secrets(s.id).secret == b"pw"
    assert v.delete_servers([s.id, d.id]) == 2
    assert v.list_servers() == []


def test_secrets_not_plaintext_on_disk(ctx):
    ctx.vault.add_server(mk(), ServerSecrets(secret=b"Sup3rSecretPW!", key_passphrase="phrase-xyz",
                                             notes="note-abc", post_login="cmd-qwe", env={"TOKEN": "tok-123"}))
    ctx.vault.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    raw = b"".join(p.read_bytes() for p in ctx.home.glob("vault.db*"))
    for needle in (b"Sup3rSecretPW!", b"phrase-xyz", b"note-abc", b"cmd-qwe", b"tok-123"):
        assert needle not in raw


def test_tampered_ciphertext_detected(ctx):
    s = ctx.vault.add_server(mk(), ServerSecrets(secret=b"pw"))
    ct = bytearray(ctx.vault.conn.execute("SELECT encrypted_secret FROM servers").fetchone()[0])
    ct[0] ^= 1
    ctx.vault.conn.execute("UPDATE servers SET encrypted_secret=?", (bytes(ct),))
    with pytest.raises(Exception, match="integrity"):
        ctx.vault.get_secrets(s.id)


def test_migration_from_v1(tmp_path):
    """A 0.1 vault (schema 1, PEM auth type) opens, migrates, keeps data and leaves a backup copy."""
    from sshvault.core import crypto, db
    p = tmp_path / "vault.db"
    conn = sqlite3.connect(p)
    conn.executescript(db.SCHEMA_V1)
    dek = crypto.new_key()
    salt = b"s" * 16
    kek = crypto.derive_key(MASTER, salt)
    wrapped, n = crypto.encrypt(kek, dek, b"sshmgr:dek")
    chk, cn = crypto.encrypt(dek, b"sshmgr-dek-ok")
    meta = {"kdf_salt": salt, "kdf_params": json.dumps(crypto.KDF_DEFAULTS).encode(), "dek_wrapped": wrapped,
            "dek_nonce": n, "dek_check": chk, "dek_check_nonce": cn, "version": b"1"}
    conn.executemany("INSERT INTO meta VALUES (?,?)", list(meta.items()))
    key = b"-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----\n"
    for alias, auth, secret in (("pw", "PASSWORD", b"hunter2"), ("k", "PEM", key)):
        ct, nonce = crypto.encrypt(dek, secret, b"sshmgr:server-secret:v1")
        conn.execute("INSERT INTO servers(alias,server_name,host_ip,port,username,auth_type,encrypted_secret,iv_nonce,"
                     "pem_filename) VALUES (?,?,?,?,?,?,?,?,?)", (alias, alias, "1.2.3.4", 22, "root", auth, ct, nonce,
                                                                  "id.pem" if auth == "PEM" else None))
    conn.commit()
    conn.close()
    v = Vault(p)
    assert v.migrated == [2]
    assert (tmp_path / "vault.db.pre-v2.bak").exists()
    v.unlock(MASTER)
    assert v.get("k").auth_type == "KEY" and v.get("k").key_filename == "id.pem"
    assert v.get_secrets(v.get("pw").id).secret == b"hunter2"
    v.close()
    assert Vault(p).migrated == []                      # idempotent


def test_newer_schema_refused(tmp_path):
    from sshvault.core import db
    p = tmp_path / "v.db"
    Vault(p).close()
    c = sqlite3.connect(p)
    c.execute("UPDATE meta SET value=? WHERE key='schema_version'", (b"99",))
    c.commit()
    c.close()
    with pytest.raises(db.SchemaError):
        Vault(p)


def test_legacy_vault_adopted_by_copy(tmp_path, monkeypatch):
    from sshvault.core.context import AppContext
    appdata = tmp_path / "appdata"
    (appdata / "SSHManager").mkdir(parents=True)
    old = Vault(appdata / "SSHManager" / "vault.db")
    old.initialize(MASTER)
    old.add_server(mk(), ServerSecrets(secret=b"pw"))
    old.close()
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setenv("SSHVAULT_HOME", str(tmp_path / "new"))
    ctx = AppContext(tmp_path / "new")
    assert ctx.legacy_imported and (appdata / "SSHManager" / "vault.db").exists()
    ctx.vault.unlock(MASTER)
    assert ctx.vault.get("web") is not None
    ctx.vault.close()


def test_settings_persist_validate_reset(home):
    p = home / "settings.json"
    s = Settings.load(p)
    s.set("theme", "dark")
    s.set("auto_lock_minutes", 5)
    with pytest.raises(ValueError):
        s.set("theme", "purple")
    s.push_recent("a"); s.push_recent("b"); s.push_recent("a")
    s.save(p)
    s2 = Settings.load(p)
    assert (s2.theme, s2.auto_lock_minutes, s2.recent) == ("dark", 5, ["a", "b"])
    p.write_text(json.dumps({"theme": "neon", "font_size": 99, "close_to_tray": False}))
    s3 = Settings.load(p)
    assert s3.theme == "system" and s3.font_size == 10 and s3.close_to_tray is False
    s3.shortcut_lock = "Ctrl+K"
    assert s3.shortcut_conflicts()
    s3.vault_path = "X"
    s3.reset_preferences()
    assert s3.close_to_tray is True and s3.vault_path == "X"


def test_activity_log_chain_detects_tampering(ctx):
    ctx.log.add("unlock")
    ctx.log.add("connect", "web", "integrated")
    ctx.log.add("lock")
    assert ctx.log.verify() == (True, 3, None)
    ctx.vault.conn.execute("UPDATE activity SET detail='x' WHERE event='connect'")
    ok, n, bad = ctx.log.verify()
    assert not ok and bad is not None


def test_portable_backup_roundtrip_and_tamper(ctx, tmp_path):
    v = ctx.vault
    s = v.add_server(mk(), ServerSecrets(secret=b"pw", notes="hello"))
    v.save_tunnel(Tunnel(server_id=s.id, kind="L", bind_port=8080, dest_host="db", dest_port=5432, auto_start=True))
    data = backup.create_portable(v, "backup-pass-1", known_hosts="h ssh-rsa AAAA\n", settings={"theme": "dark"})
    assert b"hello" not in data and b"pw\"" not in data
    with pytest.raises(WrongPassword):
        backup.open_portable(data, "wrong-pass-1")
    doc = json.loads(data)
    doc["count"] = 99                                   # header is authenticated
    with pytest.raises(WrongPassword):
        backup.open_portable(json.dumps(doc).encode(), "backup-pass-1")
    c = backup.open_portable(data, "backup-pass-1")
    assert c.aliases == ["web"] and c.settings == {"theme": "dark"}
    v.delete_servers([s.id])
    res = backup.restore(v, c, ctx.backup_dir)
    assert res["added"] == ["web"]
    assert v.get_secrets(v.get("web").id).notes == "hello"
    assert v.list_tunnels()[0].dest_port == 5432
    res = backup.restore(v, c, ctx.backup_dir, mode="rename")
    assert res["renamed"] == ["web → web-2"]
    assert list(ctx.backup_dir.glob("pre-restore-*.vaultdb"))


def test_legacy_export_import(ctx):
    """0.1 'ssh-mgr export' files can be restored."""
    from sshvault.core import crypto
    import os
    salt = os.urandom(16)
    key = crypto.derive_key("export-pass", salt)
    payload = {"servers": [{"alias": "old", "server_name": "Old", "host_ip": "5.6.7.8", "port": 22, "username": "u",
                            "auth_type": "PASSWORD", "pem_filename": None,
                            "secret": base64.b64encode(b"oldpw").decode()}]}
    ct, n = crypto.encrypt(key, json.dumps(payload).encode(), b"sshmgr:export:v1")
    doc = {"format": "sshmgr-export", "version": 1, "kdf": {"alg": "argon2id", "salt": base64.b64encode(salt).decode(),
           **crypto.KDF_DEFAULTS}, "nonce": base64.b64encode(n).decode(), "ciphertext": base64.b64encode(ct).decode()}
    c = backup.open_portable(json.dumps(doc).encode(), "export-pass")
    backup.restore(ctx.vault, c, ctx.backup_dir)
    assert ctx.vault.get_secrets(ctx.vault.get("old").id).secret == b"oldpw"


def test_snapshot_and_retention(ctx, tmp_path):
    ctx.vault.add_server(mk(), ServerSecrets(secret=b"pw"))
    for _ in range(3):
        backup.snapshot(ctx.vault, tmp_path / "b")
        import time; time.sleep(1.05)
    backup.prune(tmp_path / "b", keep=2)
    snaps = sorted((tmp_path / "b").glob("auto-*.vaultdb"))
    assert len(snaps) == 2
    c = backup.open_snapshot(snaps[-1], MASTER)
    assert c.aliases == ["web"]


def test_importers(tmp_path):
    key = tmp_path / "k.pem"
    key.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n-----END OPENSSH PRIVATE KEY-----\n")
    hdr, rows = importers.read_csv(f"Name,IP,User,Password,Key,Env\nProd API,1.2.3.4,root,pw1,,production\n"
                                   f"Stage,5.6.7.8,ubuntu,,{key},staging\nBad,,x,y,,\n")
    m = importers.guess_mapping(hdr)
    c = importers.from_mapped_rows(rows, m)
    assert c[0]["alias"] == "prod-api" and base64.b64decode(c[0]["secret_b64"]) == b"pw1" and not c[0]["problem"]
    assert c[1]["auth_type"] == "KEY" and c[1]["environment"] == "staging"
    assert c[2]["problem"]
    txt = importers.parse_txt("Production AWS\nIP: 12.23.45.2\nUser: root\nPassword: p@ss\n\n"
                              "ubuntu@10.0.0.9:2222 secretpw\nssh -i C:/nokey.pem ec2-user@3.3.3.3\n")
    assert txt[0]["name"] == "Production AWS" and txt[0]["host"] == "12.23.45.2"
    assert txt[1]["port"] == 2222 and base64.b64decode(txt[1]["secret_b64"]) == b"secretpw"
    assert txt[2]["problem"]                             # key file missing
    cfg = importers.parse_ssh_config(f"Host *\n  User x\nHost bastion\n  HostName 9.9.9.9\n  User admin\n"
                                     f"Host app\n  HostName 10.1.1.1\n  Port 2200\n  IdentityFile {key}\n  ProxyJump bastion\n")
    assert [x["alias"] for x in cfg] == ["bastion", "app"]
    assert cfg[1]["options"]["jump_alias"] == "bastion" and cfg[1]["auth_type"] == "KEY" and cfg[0]["auth_type"] == "AGENT"
    js = importers.parse_json('[{"name":"J","hostname":"7.7.7.7","user":"me","password":"x","tags":["a","b"]}]')
    assert js[0]["host"] == "7.7.7.7" and js[0]["tags"] == ["a", "b"]
