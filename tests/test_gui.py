"""Desktop app tests: drive the real Qt widgets offscreen against the local test SSH server."""
import os
import socket
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from conftest import MASTER, AutoPrompter, add_server  # noqa: E402

QAPP = QApplication.instance() or QApplication([])
QAPP.setQuitOnLastWindowClosed(False)


def wait_until(cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QAPP.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    QAPP.processEvents()
    return cond()


def screen_text(term) -> str:
    return "\n".join(term.screen.display)


@pytest.fixture
def app(ctx):
    from sshvault.app import VaultApp
    a = VaultApp(QAPP, ctx, background=True)
    a.sessions.prompter = AutoPrompter()
    yield a
    a._shutdown()
    a.ipc.server.close()
    a.window.deleteLater()
    QAPP.processEvents()


# ------------------------------------------------------------------ lock screen
def test_lock_screen_and_unlock(app, ctx):
    w = app.window
    assert w.root_stack.currentIndex() == 0          # initialize() leaves the vault unlocked
    app.lock()
    assert not ctx.vault.is_unlocked and w.root_stack.currentWidget() is w.lock_panel
    w.lock_panel.pw.setText("wrong password")
    w.lock_panel.submit()
    assert not ctx.vault.is_unlocked and "not correct" in w.lock_panel.err.text().lower()
    w.lock_panel.pw.setText(MASTER)
    w.lock_panel.submit()
    assert ctx.vault.is_unlocked and w.root_stack.currentIndex() == 0
    events = [e["event"] for e in ctx.log.entries()]
    assert "unlock_failed" in events and "lock" in events and "unlock" in events
    for key in w.pages:                                # every page builds and refreshes
        w.show_page(key)
        QAPP.processEvents()


def test_tray_menu_lists_favorites_and_lock(app, ctx, sshd):
    add_server(ctx, sshd, "fav1", favorite=True)
    app._build_tray_menu()
    texts = [a.text() for a in app.tray_menu.actions()]
    for t in ("Open SSH Vault", "Quick Connect…", "Favorite Servers", "Recent Connections", "Active Sessions",
              "Lock Vault", "Settings", "Exit"):
        assert t in texts
    fav_menu = [a for a in app.tray_menu.actions() if a.text() == "Favorite Servers"][0].menu()
    assert [a.text() for a in fav_menu.actions()] == ["fav1"]


# ------------------------------------------------------------------- terminal
def test_integrated_terminal_session(app, ctx, sshd):
    s = add_server(ctx, sshd, "web", environment="production")
    app.connect_server(s, external=False)
    sp = app.window.pages["sessions"]
    assert wait_until(lambda: sp.tabs.count() == 1)
    tab = sp.tabs.widget(0)
    term = tab.term
    assert wait_until(lambda: "welcome" in screen_text(term)), screen_text(term)
    assert "✓" in screen_text(term)                                   # UTF-8
    assert term.screen.buffer[0][0].fg == "green"                      # ANSI colour parsed
    assert app.ctx.vault.get("web").connect_count == 1
    # typing goes to the server and output comes back
    QTest.keyClicks(term, "echo hello-gui")
    QTest.keyClick(term, Qt.Key.Key_Return)
    assert wait_until(lambda: screen_text(term).count("hello-gui") >= 2)
    QTest.keyClick(term, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    assert wait_until(lambda: "^C" in screen_text(term))
    # resize -> PTY window change
    term.resize(500, 300)
    QAPP.processEvents()
    cols, rows = term.size_cells()
    assert wait_until(lambda: sshd.resizes and sshd.resizes[-1] == (cols, rows))
    # production banner is shown for production servers
    from PySide6.QtWidgets import QFrame
    assert any(f.property("role") == "banner-prod" for f in tab.findChildren(QFrame))
    # server ends the shell -> tab shows reconnect
    QTest.keyClicks(term, "exit")
    QTest.keyClick(term, Qt.Key.Key_Return)
    assert wait_until(lambda: not tab.sess.alive and not tab.reconnect_btn.isHidden())
    app.sessions.reconnect(tab.sess)
    assert wait_until(lambda: tab.sess.alive and screen_text(term).count("welcome") >= 1)
    app.disconnect_server(s.id)
    assert sp.tabs.count() == 0
    assert "disconnect" in [e["event"] for e in ctx.log.entries()]


def test_failed_connection_is_reported(app, ctx):
    from sshvault.core.models import Server, ServerSecrets
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        port = sk.getsockname()[1]
    s = ctx.vault.add_server(Server(alias="dead", name="dead", host="127.0.0.1", port=port, username="x",
                                    options=__import__("sshvault.core.models", fromlist=["ServerOptions"])
                                    .ServerOptions(retries=0, connect_timeout=2)), ServerSecrets(secret=b"pw"))
    app.connect_server(s, external=False)
    tab = app.window.pages["sessions"].tabs.widget(0)
    assert wait_until(lambda: "Not connected" in tab.status.text(), 15)
    assert "connect_failed" in [e["event"] for e in ctx.log.entries()]


def test_terminal_widget_emulation():
    from sshvault.ui.terminal import TerminalWidget
    t = TerminalWidget(scrollback=1000)
    t.resize(640, 400)
    QAPP.processEvents()
    sent = []
    t.send.connect(sent.append)
    for i in range(200):
        t.feed(f"line {i}\r\n".encode())
    assert len(t.screen.history.top) > 100
    t.offset = 50
    t.repaint()                                    # scrollback renders without error
    t.offset = 0
    # alternate screen (vim/htop) does not touch the main buffer or scrollback
    before = list(t.screen.display)
    hist = len(t.screen.history.top)
    t.feed(b"\x1b[?1049h\x1b[2J\x1b[HFULLSCREEN")
    assert "FULLSCREEN" in t.screen.display[0]
    for _ in range(100):
        t.feed(b"x\r\n")
    t.feed(b"\x1b[?1049l")
    assert list(t.screen.display) == before and len(t.screen.history.top) == hist
    # application cursor keys
    QTest.keyClick(t, Qt.Key.Key_Up)
    t.feed(b"\x1b[?1h")
    QTest.keyClick(t, Qt.Key.Key_Up)
    assert sent[-2:] == [b"\x1b[A", b"\x1bOA"]
    # bracketed paste
    t.feed(b"\x1b[?2004h")
    t.paste("a\nb")
    assert sent[-1] == b"\x1b[200~a\rb\x1b[201~"
    # selection + copy
    t.reset()
    t.feed(b"copy me please")
    t.sel_a, t.sel_b = (len(t.screen.history.top), 0), (len(t.screen.history.top), 6)
    assert t.selected_text() == "copy me"
    # 256 colour / truecolour
    t.feed(b"\r\n\x1b[38;5;196mR\x1b[38;2;1;2;3mT\x1b[0m")
    row = t.screen.cursor.y
    assert t.screen.buffer[row][0].fg == "ff0000" and t.screen.buffer[row][1].fg == "010203"
    t.repaint()


# ------------------------------------------------------------------- tunnels
def _echo_server():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()

    def loop():
        while True:
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=lambda c=c: [c.sendall(d) for d in iter(lambda: c.recv(1024), b"")],
                             daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return srv


def test_tunnel_page_start_stop(app, ctx, sshd):
    from sshvault.core.models import Tunnel
    from sshvault.ssh.tunnels import port_available
    s = add_server(ctx, sshd, "db")
    echo = _echo_server()
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        lport = sk.getsockname()[1]
    t = ctx.vault.save_tunnel(Tunnel(server_id=s.id, kind="L", name="echo", bind_port=lport,
                                     dest_host="127.0.0.1", dest_port=echo.getsockname()[1]))
    page = app.window.pages["tunnels"]
    app.window.show_page("tunnels")
    page.table.selectRow(0)
    page.toggle()
    assert wait_until(lambda: app.sessions.tunnel_state(t) == "running")
    with socket.create_connection(("127.0.0.1", lport), timeout=5) as c:
        c.sendall(b"ping-through-tunnel")
        assert c.recv(100) == b"ping-through-tunnel"
    page.refresh()
    assert "Running" in page.table.item(0, 6).text()
    page.table.selectRow(0)
    page.toggle()
    assert wait_until(lambda: port_available("127.0.0.1", lport))
    echo.close()


# ---------------------------------------------------------------------- SFTP
def test_file_transfers_page(app, ctx, sshd, tmp_path):
    s = add_server(ctx, sshd, "files")
    page = app.window.pages["transfers"]
    page.open_for(s)
    assert wait_until(lambda: page.sftp is not None and page.remote.isEnabled())
    src = tmp_path / "upload.bin"
    src.write_bytes(os.urandom(300_000))
    page.upload_paths([str(src)])
    root = sshd.root
    assert wait_until(lambda: (root / "upload.bin").exists() and (root / "upload.bin").stat().st_size == 300_000, 15)
    assert (root / "upload.bin").read_bytes() == src.read_bytes()
    assert wait_until(lambda: any(page.remote.item(r, 0) and page.remote.item(r, 0).text() == "upload.bin"
                                  for r in range(page.remote.rowCount())))
    # download back to a different folder
    dl = tmp_path / "dl"
    dl.mkdir()
    page.set_local(str(dl))
    page.download_paths(["/upload.bin"])
    assert wait_until(lambda: (dl / "upload.bin").exists() and (dl / "upload.bin").stat().st_size == 300_000, 15)
    # mkdir via the page's remote operation helper
    page._remote_op(lambda c: c.mkdir("/newdir"), "")
    assert wait_until(lambda: (root / "newdir").is_dir())
    page.close_sftp()


# ----------------------------------------------------------------------- IPC
def _ipc_call(op, **params):
    from sshvault.win import ipc
    box = {}
    th = threading.Thread(target=lambda: box.update(r=ipc.request(op, wait_s=5, **params)), daemon=True)
    th.start()
    assert wait_until(lambda: not th.is_alive(), 15)
    return box["r"]


def test_ipc_launch_policies_and_tickets(app, ctx, sshd):
    add_server(ctx, sshd, "cli1")
    assert _ipc_call("ping")["ok"] is True
    r = _ipc_call("get_launch", alias="cli1")
    assert r["ok"] and r["server"]["alias"] == "cli1" and r["server"]["secret_b64"]
    assert _ipc_call("get_launch", alias="nope")["ok"] is False
    ctx.settings.cli_access = "deny"
    assert "turned off" in _ipc_call("get_launch", alias="cli1")["error"]
    # a ticket issued by the GUI works once, even with terminal access turned off
    app.tickets["T1"] = ("cli1", time.monotonic() + 30)
    assert _ipc_call("get_launch", alias="cli1", ticket="T1")["ok"] is True
    assert _ipc_call("get_launch", alias="cli1", ticket="T1")["ok"] is False
    # tickets are bound to their server and expire
    app.tickets["T2"] = ("other", time.monotonic() + 30)
    assert _ipc_call("get_launch", alias="cli1", ticket="T2")["ok"] is False
    app.tickets["T3"] = ("cli1", time.monotonic() - 1)
    assert _ipc_call("get_launch", alias="cli1", ticket="T3")["ok"] is False
    # lock over IPC
    assert _ipc_call("lock")["ok"] and not ctx.vault.is_unlocked
    events = [e["event"] for e in ctx.log.entries()]
    assert events.count("cli_access") == 2


def test_ipc_rejects_wrong_token(app):
    from sshvault.win import ipc
    path = r"\\.\pipe" + "\\" + ipc.pipe_name()
    box = {}

    def go():
        with open(path, "r+b", buffering=0) as f:
            f.write(b'{"token": "bad", "op": "get_launch", "alias": "x"}\n')
            box["r"] = f.read(4096)
    th = threading.Thread(target=go, daemon=True)
    th.start()
    assert wait_until(lambda: not th.is_alive())
    assert b"unauthorised" in box["r"]


# -------------------------------------------------------------- server editor
def test_server_editor_validates_and_saves(app, ctx):
    from sshvault.ui.server_editor import ServerEditor
    d = ServerEditor(app.window, app)
    d.name.setText("My API")
    assert d.alias.text() == "my-api"
    d.alias.setText("bad alias!")
    d.save()
    assert d.saved is None and d.err.text()
    d.alias.setText("api1")
    d.host.setText("10.1.2.3")
    d.user.setText("deploy")
    d.pw.setText("s3cret")
    d.env.setCurrentText("staging")
    d.tags.setText("aws, web")
    d.envvars.setPlainText("APP_ENV=staging")
    d.post.setPlainText("uptime")
    d.save()
    assert d.saved is not None
    s = ctx.vault.get("api1")
    assert s.host == "10.1.2.3" and s.environment == "staging" and s.tags == ["aws", "web"]
    sec = ctx.vault.get_secrets(s.id)
    assert sec.secret == b"s3cret" and sec.env == {"APP_ENV": "staging"} and sec.post_login == "uptime"
    # editing without touching the password keeps it
    d2 = ServerEditor(app.window, app, s)
    d2.desc.setText("changed")
    d2.save()
    assert ctx.vault.get_secrets(s.id).secret == b"s3cret"
    assert ctx.vault.get("api1").description == "changed"


def test_import_wizard_csv(app, ctx, tmp_path):
    from sshvault.ui.dialogs import ImportWizard
    p = tmp_path / "servers.csv"
    p.write_text("Server,IP,User,Password\nalpha,10.0.0.1,root,pw1\nbeta,10.0.0.2,admin,pw2\n,missing,,\n",
                 encoding="utf-8")
    w = ImportWizard(app, app.window)
    w.load(p)
    assert w.stack.currentIndex() == 1               # column mapping page
    assert w.map_boxes["host"].currentData() == 1
    w.mapped()
    assert w.stack.currentIndex() == 2 and w.table.rowCount() == 3
    w.do_import()
    assert w.stack.currentIndex() == 3
    assert {s.alias for s in ctx.vault.list_servers()} == {"alpha", "beta"}
    assert ctx.vault.get_secrets(ctx.vault.get("beta").id).secret == b"pw2"
    assert not w.del_box.isHidden()                  # offers deleting the plaintext source
    assert p.exists()                                # ...but never deletes it by itself


def test_parse_hotkey():
    from sshvault.ui.main_window import parse_hotkey
    assert parse_hotkey("Ctrl+Alt+S") == (0x2 | 0x1, ord("S"))
    assert parse_hotkey("Ctrl+Shift+F5") == (0x2 | 0x4, 0x74)
    assert parse_hotkey("S") is None and parse_hotkey("") is None


def test_ipc_quit_for_installer(app):
    assert _ipc_call("quit")["ok"] is True
    assert app.quitting
