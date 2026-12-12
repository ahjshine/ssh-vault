"""High-security master password change: key rotation, KDF profiles, atomicity, policy, dialog."""
import os
import shutil
import sqlite3

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from conftest import MASTER  # noqa: E402

NEW = "orbit Lantern velvet 42 canyon"


def _add(ctx, alias, secret=b"server-pw", **sec):
    from sshvault.core.models import Server, ServerSecrets
    return ctx.vault.add_server(Server(alias=alias, name=alias, host="10.0.0.1", port=22, username="u"),
                                ServerSecrets(secret=secret, **sec))


def _row(path, alias):
    c = sqlite3.connect(path)
    r = c.execute("SELECT encrypted_secret, iv_nonce FROM servers WHERE alias=?", (alias,)).fetchone()
    c.close()
    return bytes(r[0]), bytes(r[1])


def test_rotation_makes_old_copies_useless_for_current_secrets(ctx, tmp_path):
    from sshvault.core import crypto
    from sshvault.core.vault import SECRET_AAD, Vault
    s = _add(ctx, "a", notes="n1", post_login="uptime", env={"K": "V"})
    ctx.vault.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    stolen = tmp_path / "stolen.db"
    shutil.copy2(ctx.vault_path, stolen)                      # attacker's old copy
    r = ctx.vault.change_master(MASTER, NEW)
    assert r == {"rotated": True, "secrets": 1, "profile": "standard"}
    # the running vault keeps working with the new key, everything decrypts
    sec = ctx.vault.get_secrets(s.id)
    assert sec.secret == b"server-pw" and sec.notes == "n1" and sec.env == {"K": "V"}
    ctx.vault.lock()
    ctx.vault.unlock(NEW)
    assert ctx.vault.get_secrets(s.id).post_login == "uptime"
    with pytest.raises(Exception):
        ctx.vault.unlock(MASTER)
    # old copy + old password gives the OLD data key, which cannot decrypt the current file
    old = Vault(stolen)
    old_dek = old._unwrap(MASTER)
    old.close()
    ct, nonce = _row(ctx.vault_path, "a")
    with pytest.raises(crypto.InvalidTag):
        crypto.decrypt(old_dek, ct, nonce, SECRET_AAD)


def test_without_rotation_old_key_still_works_on_new_file(ctx, tmp_path):
    """Documents why rotation is the default."""
    from sshvault.core import crypto
    from sshvault.core.vault import SECRET_AAD, Vault
    _add(ctx, "b")
    ctx.vault.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    stolen = tmp_path / "stolen.db"
    shutil.copy2(ctx.vault_path, stolen)
    assert ctx.vault.change_master(MASTER, NEW, rotate_key=False)["rotated"] is False
    old = Vault(stolen)
    old_dek = old._unwrap(MASTER)
    old.close()
    ct, nonce = _row(ctx.vault_path, "b")
    assert crypto.decrypt(old_dek, ct, nonce, SECRET_AAD) == b"server-pw"


def test_high_kdf_profile_and_back(ctx):
    _add(ctx, "c")
    assert ctx.vault.kdf_profile() == "standard"
    ctx.vault.change_master(MASTER, NEW, kdf_profile="high")
    assert ctx.vault.kdf_profile() == "high"
    ctx.vault.lock()
    ctx.vault.unlock(NEW)
    ctx.vault.change_master(NEW, MASTER + " again")        # keeps 'high' when not specified
    assert ctx.vault.kdf_profile() == "high"


def test_wrong_current_or_same_password_changes_nothing(ctx):
    from sshvault.core.models import ValidationError
    from sshvault.core.vault import WrongPassword
    s = _add(ctx, "d")
    with pytest.raises(WrongPassword):
        ctx.vault.change_master("not the password", NEW)
    with pytest.raises(ValidationError):
        ctx.vault.change_master(MASTER, MASTER)
    assert ctx.vault.verify_master(MASTER) and ctx.vault.get_secrets(s.id).secret == b"server-pw"


def test_failure_midway_rolls_back(ctx, monkeypatch):
    from sshvault.core import crypto
    for i in range(3):
        _add(ctx, f"e{i}", secret=f"pw{i}".encode())
    real = crypto.encrypt
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 4:
            raise OSError("disk full (simulated)")
        return real(*a, **k)
    monkeypatch.setattr(crypto, "encrypt", flaky)
    with pytest.raises(OSError):
        ctx.vault.change_master(MASTER, NEW)
    monkeypatch.setattr(crypto, "encrypt", real)
    ctx.vault.lock()
    ctx.vault.unlock(MASTER)                                  # old password still valid
    assert [ctx.vault.get_secrets(s.id).secret for s in ctx.vault.list_servers()] == [b"pw0", b"pw1", b"pw2"]


def test_tampered_kdf_parameters_rejected(ctx):
    import json
    ctx.vault._meta_set({"kdf_params": json.dumps({"iterations": 1, "lanes": 1, "memory_cost": 8}).encode()})
    with pytest.raises(ValueError):
        ctx.vault.verify_master(MASTER)


def test_password_policy():
    from sshvault.core.password_policy import assess
    assert not assess("short1!").acceptable
    assert not assess("password123456").acceptable                       # common base word
    assert not assess("abcdefghijklmnop").acceptable                     # run
    assert not assess("webserver-is-my-server-99", context=["webserver"]).acceptable
    assert not assess(NEW, old=NEW).acceptable                            # same as current
    assert not assess(NEW + "!", old=NEW).acceptable                      # small variation of current
    strong = assess(NEW, context=["webserver"], old=MASTER)
    assert strong.acceptable and strong.score >= 3


def test_dialog_end_to_end(ctx):
    import time
    import test_gui as G
    from sshvault.app import VaultApp
    from sshvault.ui.dialogs import ChangeMasterDialog
    s = _add(ctx, "webserver")
    snaps = ctx.backup_dir
    snaps.mkdir(parents=True, exist_ok=True)
    (snaps / "auto-1.vaultdb").write_bytes(b"x")
    app = VaultApp(G.QAPP, ctx, background=True)
    try:
        d = ChangeMasterDialog(app, app.window)
        assert len(d.copies) == 1
        d.old.setText(MASTER)
        d.new.setText("webserver2024!!")                     # context word + weak
        d.new2.setText("webserver2024!!")
        assert not d.go_btn.isEnabled() and d.meter.issues.text()
        d.new.setText(NEW)
        d.new2.setText(NEW + "x")
        assert not d.go_btn.isEnabled() and "do not match" in d.match.text()
        d.new2.setText(NEW)
        assert d.go_btn.isEnabled()
        # wrong current password twice -> throttled
        for _ in range(2):
            d.old.setText("wrong master pw")
            d._update()
            d.go()
            assert G.wait_until(lambda: not getattr(d, "_working", False), 20)
        assert "not correct" in d.err.text() and d.wait_until > time.monotonic()
        d.old.setText(MASTER)
        d._update()
        assert not d.go_btn.isEnabled()                     # still waiting
        d.wait_until = 0
        d.old.setText(MASTER)
        d._update()
        d.del_copies.setChecked(True)
        d.go()
        assert G.wait_until(lambda: d.result() == d.DialogCode.Accepted, 30), d.err.text()
        assert d.result_info["rotated"] and d.result_info["deleted_copies"] == 1
        assert not (snaps / "auto-1.vaultdb").exists()
        assert d.new.text() == "" and d.old.text() == ""     # fields cleared
        ctx.vault.lock()
        ctx.vault.unlock(NEW)
        assert ctx.vault.get_secrets(s.id).secret == b"server-pw"
        details = [e["detail"] for e in ctx.log.entries() if e["event"] == "master_changed"]
        assert details and "re-encrypted" in details[0] and NEW not in details[0]
    finally:
        app._shutdown()
        app.ipc.server.close()


def test_new_vault_requires_strong_master(home):
    import test_gui as G
    from sshvault.app import VaultApp
    from sshvault.core.context import AppContext
    ctx = AppContext(home)
    app = VaultApp(G.QAPP, ctx, background=True)
    try:
        p = app.window.lock_panel
        assert p.setup and p.meter.isVisibleTo(p)
        p.pw.setText("password12345")
        p.pw2.setText("password12345")
        p.submit()
        assert not ctx.vault.is_initialized() and "stronger" in p.err.text()
        p.pw.setText(NEW)
        p.pw2.setText(NEW)
        p.submit()
        assert ctx.vault.is_initialized() and ctx.vault.is_unlocked
    finally:
        app._shutdown()
        app.ipc.server.close()
        ctx.vault.close()
