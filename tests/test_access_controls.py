"""Use temporary vaults, an isolated SSH server and offscreen Qt widgets."""
import json
import socket
import threading
import time
from types import SimpleNamespace

import pytest

from conftest import MASTER, add_server
from test_gui import app, screen_text, wait_until  # noqa: F401
from sshvault import cli
from sshvault.core.models import ServerOptions, Tunnel, ValidationError
from sshvault.core.settings import Settings
from sshvault.core.vault import VaultError
from sshvault.ui.sessions import session_limit


def test_optional_limits_round_trip(ctx, sshd):
    assert not ctx.settings.disconnect_on_lock
    assert not ctx.settings.max_unlock_minutes and not ctx.settings.max_session_minutes
    ctx.settings.set("max_session_minutes", 30)
    ctx.settings.set("max_unlock_minutes", 90)
    ctx.settings.set("disconnect_on_lock", True)
    ctx.save_settings()
    saved = Settings.load(ctx.home / "settings.json")
    assert saved.disconnect_on_lock and (saved.max_session_minutes, saved.max_unlock_minutes) == (30, 90)
    for bad in (0, -3, 1441, "15", True):
        with pytest.raises(ValidationError):
            add_server(ctx, sshd, "invalid", options=ServerOptions(session_minutes=bad))
    jump = add_server(ctx, sshd, "jump", options=ServerOptions(session_minutes=15, integrated_only=True))
    host = add_server(ctx, sshd, "box", options=ServerOptions(session_minutes=25, jump_alias=jump.alias))
    target = ctx.target_for(ctx.vault.get(host.alias))
    assert session_limit(saved, target) == 15
    saved.max_session_minutes = 8
    assert session_limit(saved, target) == 8
    with pytest.raises(VaultError, match="integrated"):
        ctx.target_for(host, external=True)


def test_integrated_only_editor_and_external_launch(app, ctx, sshd):
    from sshvault.ui.server_editor import ServerEditor
    host = add_server(ctx, sshd, "demo", options=ServerOptions(connection_method="external"))
    editor = ServerEditor(app.window, app, host)
    editor.integrated_only.setChecked(True)
    editor.session_limit.setValue(25)
    assert not editor.method.isEnabled()
    editor.save()
    saved = ctx.vault.get("demo")
    assert saved.options.integrated_only and saved.options.session_minutes == 25
    assert ctx.effective(saved)["method"] == "integrated"
    ctx.settings.cli_access = "allow"
    assert not app._ipc_launch("demo", "")["ok"]
    app.tickets["one"] = ("demo", time.monotonic() + 30)
    assert not app._ipc_launch("demo", "one")["ok"]
    assert "one" not in app.tickets
    assert ctx.log.entries()[0]["event"] == "access_denied"


def test_standalone_cli_respects_jump_restriction(ctx, sshd, monkeypatch):
    from sshvault.win import ipc
    add_server(ctx, sshd, "bastion", options=ServerOptions(integrated_only=True))
    add_server(ctx, sshd, "demo", options=ServerOptions(jump_alias="bastion"))
    ctx.vault.lock()
    monkeypatch.setattr(ipc, "read_token", lambda: None)
    monkeypatch.setattr(cli, "_ctx", lambda: ctx)
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli.getpass, "getpass", lambda *_: MASTER)
    with pytest.raises(VaultError, match="integrated"):
        cli._launch_material("demo", None)
    assert not ctx.vault.is_unlocked
    with pytest.raises(RuntimeError, match="approval"):
        cli._launch_material("demo", "stale")


def test_absolute_lock_expires_tickets_even_with_idle_off(app, ctx, sshd):
    add_server(ctx, sshd, "demo")
    ctx.settings.auto_lock_minutes = 0
    ctx.settings.max_unlock_minutes = 1
    ctx.settings.cli_access = "allow"
    app.reset_idle()
    assert app.idle_timer.isActive() and app.idle_timer.remainingTime() <= 60000
    assert app._ipc_launch("demo", "")["ok"]
    app.tickets["stale"] = ("demo", time.monotonic() - 1)
    assert not app._ipc_launch("demo", "stale")["ok"]
    app.tickets["live"] = ("demo", time.monotonic() + 20)
    app._unlocked_since = time.monotonic() - 61
    assert not app._ipc_launch("demo", "live")["ok"]
    assert not ctx.vault.is_unlocked and not app.tickets and not app.idle_timer.isActive()
    ctx.vault.unlock(MASTER)
    assert not app._ipc_launch("demo", "live")["ok"]
    assert app.idle_timer.isActive()


def test_shared_expiry_closes_terminal_sftp_and_tunnel(app, ctx, sshd):
    from sshvault.ssh.tunnels import port_available
    host = add_server(ctx, sshd, "demo", options=ServerOptions(session_minutes=3))
    tab = app.sessions.open_terminal(host)
    assert wait_until(lambda: "welcome" in screen_text(app.window.pages["sessions"].tabs.widget(0).term))
    conn = tab.conn
    deadline = conn.deadline
    assert 150 < deadline - time.monotonic() <= 180
    files = app.window.pages["transfers"]
    files.open_for(host)
    assert wait_until(lambda: files.sftp is not None and files.remote.isEnabled())
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        port = sk.getsockname()[1]
    spec = ctx.vault.save_tunnel(Tunnel(server_id=host.id, kind="L", name="local", bind_port=port,
                                       dest_host="127.0.0.1", dest_port=sshd.port))
    app.sessions.start_tunnel(spec)
    assert wait_until(lambda: app.sessions.tunnel_state(spec) == "running")
    assert conn.deadline == deadline
    conn.deadline = time.monotonic() + 0.05
    app.sessions._update_watch()
    assert wait_until(lambda: conn.transport is None and not tab.alive and files.sftp is None)
    assert not files.remote.isEnabled() and not conn.tunnels and port_available("127.0.0.1", port)
    assert not app.sessions._expiry.isActive()
    assert any(r["event"] == "session_expired" for r in ctx.log.entries())


def test_default_lock_preserves_sessions_then_cli_disconnects(app, ctx, sshd, monkeypatch):
    from sshvault.win import ipc
    host = add_server(ctx, sshd, "demo")
    conn = app.sessions.ensure_connected(host)
    assert wait_until(lambda: conn.active)
    assert conn.deadline is None
    app.lock()
    assert conn.active
    monkeypatch.setattr(ipc, "request", lambda op: app.handle_ipc({"op": op}))
    args = cli.build_parser().parse_args(["lock", "--disconnect"])
    assert args.fn(args) == 0
    assert not conn.active and not ctx.vault.is_unlocked
    assert any(r["event"] == "session_revoked" for r in ctx.log.entries())


def test_lock_discards_a_late_handshake(app, ctx, sshd, monkeypatch):
    from sshvault.ssh import client
    ctx.settings.disconnect_on_lock = True
    started, finish, called, closed = (threading.Event() for _ in range(4))

    def delayed(*args):
        started.set()
        finish.wait(5)
        return SimpleNamespace(is_active=lambda: True, close=closed.set)

    monkeypatch.setattr(client, "open_transport", delayed)
    conn = app.sessions.ensure_connected(add_server(ctx, sshd), then=lambda _: called.set())
    assert started.wait(3)
    app.lock()
    finish.set()
    assert closed.wait(3) and not called.is_set()
    assert not conn.active and not conn.env and not conn.post_login
    assert not app.sessions.active_connections()


def test_verified_export_redacts_and_refuses_modified_log(ctx, tmp_path):
    a, b, c = (tmp_path / f"{i}.jsonl" for i in range(3))
    ctx.log.add("connect", "Private-Host", "sensitive metadata")
    ctx.log.add("disconnect", "private-host", "private details")
    ctx.log.add("private free text", level="also private")
    assert ctx.log.export_redacted(a) == 3
    ctx.log.export_redacted(b)
    data = a.read_text()
    assert "private" not in data.lower() and "sensitive" not in data.lower()
    rows = [json.loads(line) for line in data.splitlines()]
    assert rows[0]["server"] == rows[1]["server"] and rows[0]["server"] is not None
    assert rows[0]["server"] != json.loads(b.read_text().splitlines()[0])["server"]
    assert rows[2]["event"] == rows[2]["level"] == "other" and rows[2]["server"] is None
    with pytest.raises(FileExistsError):
        ctx.log.export_redacted(a)
    assert a.read_text() == data
    ctx.vault.conn.execute("UPDATE activity SET detail='changed' WHERE event='disconnect'")
    with pytest.raises(ValueError, match="Integrity"):
        ctx.log.export_redacted(c)
    assert not c.exists()


def test_lock_during_trust_prompt_cancels_before_authentication(app, ctx, sshd, monkeypatch):
    from sshvault.ssh import client
    ctx.settings.disconnect_on_lock = True
    prompt, answer, returned, auth = (threading.Event() for _ in range(4))

    def delayed_prompt(*args):
        prompt.set()
        answer.wait(5)
        return True

    original = client.open_transport

    def track(*args):
        try:
            return original(*args)
        finally:
            returned.set()

    monkeypatch.setattr(client, "open_transport", track)
    monkeypatch.setattr(client, "_authenticate", lambda *_: auth.set())
    monkeypatch.setattr(app.sessions.prompter, "confirm_host_key", delayed_prompt)
    conn = app.sessions.ensure_connected(add_server(ctx, sshd))
    assert prompt.wait(4)
    app.lock()
    answer.set()
    assert returned.wait(4) and not auth.is_set()
    assert not ctx.known_hosts_path.exists() and not conn.active
