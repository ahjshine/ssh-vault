"""Security checks: secrets never reach disk, logs, settings, command lines, environment or the clipboard history."""
import os
import tempfile
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from conftest import add_server  # noqa: E402

SECRET_PW = "Zx9-unique-Secret-pw!"
PASSPHRASE = "unique-key-passphrase-77"


def _scan(root: Path, needles: list[bytes]) -> list[str]:
    hits = []
    for p in root.rglob("*"):
        if p.is_file():
            try:
                data = p.read_bytes()
            except OSError:
                continue
            for n in needles:
                if n in data or n in data.replace(b"\x00", b""):
                    hits.append(f"{p} contains {n[:12]!r}")
    return hits


def test_no_secret_on_disk_after_full_gui_use(ctx, sshd, client_key, tmp_path):
    import test_gui as G
    from sshvault.app import VaultApp
    from sshvault.core.models import Server, ServerSecrets
    import paramiko
    # a password server and a passphrase-protected key server
    add_server(ctx, sshd, "pw", secret=SECRET_PW.encode())   # stored only; the test server's password differs
    k = paramiko.RSAKey.generate(2048)
    import io
    buf = io.StringIO()
    k.write_private_key(buf, password=PASSPHRASE)
    pem = buf.getvalue().encode()
    sshd.keys.append(k)
    ks = ctx.vault.add_server(Server(alias="keybox", name="keybox", host="127.0.0.1", port=sshd.port,
                                     username="tester", auth_type="KEY"),
                              ServerSecrets(secret=pem, key_passphrase=PASSPHRASE, notes="secret-note-xyz"))
    before_tmp = set(Path(tempfile.gettempdir()).iterdir())
    app = VaultApp(G.QAPP, ctx, background=True)
    app.sessions.prompter = G.AutoPrompter()
    try:
        app.connect_server(ctx.vault.get("keybox"), external=False)
        sp = app.window.pages["sessions"]
        assert G.wait_until(lambda: sp.tabs.count() == 1 and "welcome" in G.screen_text(sp.tabs.widget(0).term), 15)
        app.copy_text("clip-secret", "x", secret=True)
        app.ctx.settings.push_recent("keybox")
        app.ctx.save_settings()
        app.lock()
    finally:
        app._shutdown()
        app.ipc.server.close()
    ctx.vault.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    needles = [SECRET_PW.encode(), PASSPHRASE.encode(), b"secret-note-xyz", pem[40:120],
               b"BEGIN RSA PRIVATE KEY", b"BEGIN OPENSSH PRIVATE KEY"]
    assert _scan(ctx.home, needles) == []
    new_tmp = [p for p in set(Path(tempfile.gettempdir()).iterdir()) - before_tmp if p.is_file()]
    assert _scan_files(new_tmp, needles) == []
    # the activity log holds events, never secrets
    for e in ctx.log.entries():
        assert SECRET_PW not in e["detail"] and PASSPHRASE not in e["detail"]


def _scan_files(files, needles):
    hits = []
    for p in files:
        try:
            data = p.read_bytes()
        except OSError:
            continue
        hits += [str(p) for n in needles if n in data]
    return hits


def test_ssh_command_line_and_environment_carry_no_secret(ctx, sshd):
    from sshvault.ssh import external
    s = add_server(ctx, sshd, "argcheck", secret=SECRET_PW.encode())
    tgt = ctx.target_for(s)
    args = external.build_args(s, tgt.secrets, ctx.known_hosts_path, 10, 30, [], [], None)
    assert not any(SECRET_PW in a for a in args)
    srv = external._AskpassServer({f"{s.username}@{s.host}": SECRET_PW.encode()})
    try:
        env = srv.env()
        assert not any(SECRET_PW in v for v in env.values())
    finally:
        srv.close()


def test_host_key_checking_never_disabled(ctx, sshd):
    from sshvault.core.models import ServerOptions
    from sshvault.ssh import external
    s = add_server(ctx, sshd, "hk")
    args = " ".join(external.build_args(s, ctx.target_for(s).secrets, ctx.known_hosts_path, 10, 0, [], [], None))
    assert "StrictHostKeyChecking=ask" in args and "StrictHostKeyChecking=no" not in args
    s.options = ServerOptions(host_key_policy="strict")
    args = " ".join(external.build_args(s, ctx.target_for(s).secrets, ctx.known_hosts_path, 10, 0, [], [], None))
    assert "StrictHostKeyChecking=yes" in args


def test_secret_clipboard_is_cleared_and_excluded_from_history(ctx):
    import test_gui as G
    from PySide6.QtGui import QGuiApplication
    from sshvault.app import VaultApp
    ctx.settings.clipboard_clear_seconds = 1
    app = VaultApp(G.QAPP, ctx, background=True)
    try:
        app.copy_text("p@ss-clip", "copied", secret=True)
        md = QGuiApplication.clipboard().mimeData()
        assert QGuiApplication.clipboard().text() == "p@ss-clip"
        fmts = " ".join(md.formats())
        assert "ExcludeClipboardContentFromMonitorProcessing" in fmts or QGuiApplication.platformName() != "windows"
        assert G.wait_until(lambda: QGuiApplication.clipboard().text() != "p@ss-clip", 5)
        # something the user copied afterwards is not touched
        app.copy_text("p@ss-2", "copied", secret=True)
        QGuiApplication.clipboard().setText("user text")
        G.wait_until(lambda: False, 1.5)
        assert QGuiApplication.clipboard().text() == "user text"
    finally:
        app._shutdown()
        app.ipc.server.close()


def test_tunnel_defaults_to_loopback_and_flags_exposure():
    from sshvault.core.models import Tunnel
    t = Tunnel(server_id=1, kind="L", bind_port=8080, dest_host="db", dest_port=5432)
    assert t.bind_host == "127.0.0.1" and not t.exposes_network
    t.bind_host = "0.0.0.0"
    assert t.exposes_network


def test_ipc_pipe_is_user_only_and_token_file_private(ctx):
    import test_gui as G
    from sshvault.app import VaultApp
    from sshvault.win import ipc
    app = VaultApp(G.QAPP, ctx, background=True)
    try:
        tok = ipc.token_path()
        assert tok.exists() and len(tok.read_text()) == 64
        assert tok.parent == ctx.home
        from PySide6.QtNetwork import QLocalServer
        assert app.ipc.server.socketOptions() == QLocalServer.SocketOption.UserAccessOption
    finally:
        app._shutdown()
        app.ipc.server.close()
    assert not ipc.token_path().exists()           # removed on exit
