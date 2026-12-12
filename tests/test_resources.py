"""Resource behaviour: tray start builds no GUI, the GUI is released in the tray, sessions survive, bounded
scrollback, timers that do not poll."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from conftest import MASTER, add_server  # noqa: E402
import test_gui as G  # noqa: E402


@pytest.fixture
def tray_app(ctx):
    from sshvault.app import VaultApp
    ctx.settings.start_minimized = True
    ctx.vault.lock()
    a = VaultApp(G.QAPP, ctx, background=True)
    a.prompter = G.AutoPrompter()      # picked up when the session manager is created on first use
    yield a
    a._shutdown()
    a.ipc.server.close()
    if a._window is not None:
        a._window.deleteLater()
    G.QAPP.processEvents()


def _fresh_tray_app(ctx):
    from sshvault.app import VaultApp
    VaultApp.tray_available = lambda self: True     # the offscreen test platform has no tray; Windows does
    ctx.settings.start_minimized = True
    ctx.vault.lock()
    return VaultApp(G.QAPP, ctx, background=True)


def test_tray_start_builds_no_window_and_no_ssh_stack(ctx):
    from sshvault.app import VaultApp
    orig = VaultApp.tray_available
    a = _fresh_tray_app(ctx)
    VaultApp.tray_available = orig
    try:
        G.QAPP.processEvents()
        assert a._window is None and a._sessions is None and ctx._hostkeys is None
        assert not a.idle_timer.isActive()            # locked: no auto-lock timer
        assert not a.health_timer.isActive()          # no network checks from the tray
        a._build_tray_menu()                          # the tray menu works without building either
        assert a._window is None and a._sessions is None
    finally:
        a._shutdown()
        a.ipc.server.close()


def test_pages_are_built_on_first_visit(tray_app, ctx):
    ctx.vault.unlock(MASTER)
    w = tray_app.window
    w.show()
    G.QAPP.processEvents()
    assert set(w.pages) == {ctx.settings.landing_page}
    w.show_page("activity")
    assert "activity" in w.pages and "transfers" not in w.pages
    w.hide()


def test_gui_released_in_tray_and_rebuilt(tray_app, ctx):
    ctx.vault.unlock(MASTER)
    w = tray_app.window
    w.show()
    for k in ("servers", "tunnels", "transfers", "settings"):
        w.show_page(k)
    G.QAPP.processEvents()
    w.hide()
    assert tray_app.release_timer.isActive()
    tray_app.release_gui()
    G.QAPP.processEvents()
    assert tray_app._window is None
    w2 = tray_app.window                               # opening again builds a fresh window, unlocked state kept
    w2.show()
    G.QAPP.processEvents()
    assert w2 is not w and w2.root_stack.currentIndex() == 0 and len(w2.pages) == 1
    w2.hide()


def test_sessions_survive_release_and_free_on_close(tray_app, ctx, sshd):
    ctx.vault.unlock(MASTER)
    s = add_server(ctx, sshd, "keep")
    tray_app.connect_server(s, external=False)
    sp = tray_app.window.pages["sessions"]
    assert G.wait_until(lambda: sp.tabs.count() == 1 and sp.tabs.widget(0).sess.alive)
    tray_app.window.show_page("settings")
    tray_app.window.show_page("servers")
    tray_app.window.hide()
    tray_app.release_gui()
    G.QAPP.processEvents()
    w = tray_app._window
    assert w is not None and set(w.pages) == {"sessions"}          # everything else freed
    tab = w.pages["sessions"].tabs.widget(0)
    assert tab.sess.alive
    tab.sess.write(b"echo still-here\r")                            # output keeps flowing while hidden
    assert G.wait_until(lambda: "still-here" in G.screen_text(tab.term).replace("echo still-here", ""))
    assert tray_app.sessions._watch.isActive()                     # liveness check only while connected
    tray_app.disconnect_server(s.id)
    assert G.wait_until(lambda: not tray_app.sessions.connections)  # connection object released
    assert not tray_app.sessions._watch.isActive()
    assert tray_app.release_timer.isActive()                       # last session gone: release the rest
    tray_app.release_gui()
    G.QAPP.processEvents()
    assert tray_app._window is None


def test_auto_lock_timer_is_a_single_shot_aimed_at_the_deadline(tray_app, ctx, monkeypatch):
    import sshvault.app as A
    ctx.settings.auto_lock_minutes = 10
    monkeypatch.setattr(A, "idle_seconds", lambda: 240.0)
    ctx.vault.unlock(MASTER)
    G.QAPP.processEvents()
    t = tray_app.idle_timer
    assert t.isActive() and t.isSingleShot()
    assert 350_000 <= t.remainingTime() <= 361_000                 # 600 s limit - 240 s idle (minus elapsed)
    monkeypatch.setattr(A, "idle_seconds", lambda: 600.0)
    tray_app._check_idle()
    assert not ctx.vault.is_unlocked and not t.isActive()


def test_scrollback_is_compact_bounded_and_copyable():
    import pyte
    from sshvault.ui.terminal import TerminalWidget
    term = TerminalWidget(scrollback=1000)
    term.resize(800, 400)
    data = "".join(f"\x1b[3{i % 7 + 1}m{i:>6}\x1b[0m " + "x" * 60 + "\r\n" for i in range(5000)).encode()
    term.feed(data)
    hist = term.screen.history.top
    assert len(hist) == 1000                                        # bounded
    line = hist[-1]
    assert isinstance(line, tuple) and len(line) <= 3               # runs, not a dict of cells
    assert line[0][2][0] in ("red", "green", "brown", "blue", "magenta", "cyan", "white")
    # text of a scrollback line is intact (for selection / copy)
    last_hist_number = int(term._line_text(len(hist) - 1).split()[0])
    assert set(term._line_text(len(hist) - 1).split()[1]) == {"x"}
    term.sel_a, term.sel_b = (len(hist) - 1, 0), (len(hist) - 1, 5)
    assert term.selected_text().strip() == str(last_hist_number)
    term.offset = 10
    term.repaint()                                                  # paints history runs without errors
    # "clear" (ESC[3J) drops the scrollback; reset clears it too
    term.feed(b"\x1b[3J")
    assert len(term.screen.history.top) == 0
    assert isinstance(term.screen, pyte.Screen)


def test_hidden_terminal_does_not_blink_or_repaint():
    from sshvault.ui.terminal import TerminalWidget
    term = TerminalWidget()
    assert not term._blink.isActive()
    term.feed(b"hello\r\n")
    assert not term._paint_timer.isActive()                        # not visible: model updated, nothing painted
    assert "hello" in G.screen_text(term)


def test_sftp_download_read_ahead_is_bounded(monkeypatch, tmp_path):
    import paramiko
    from sshvault.ui import pages
    seen = {}
    real = paramiko.SFTPClient.get

    def spy(self, remote, local, callback=None, prefetch=True, max_concurrent_prefetch_requests=None):
        seen["limit"] = max_concurrent_prefetch_requests
        return real(self, remote, local, callback, prefetch, max_concurrent_prefetch_requests)
    monkeypatch.setattr(paramiko.SFTPClient, "get", spy)
    assert pages.PREFETCH == 64
    src = (pages.TransfersPage._transfer.__code__.co_consts, )
    assert src  # the call path is exercised end to end in test_gui.test_file_transfers_page
    # exercise the real transfer function with a stub transport-backed client
    class FakeSFTP:
        def get(self, remote, local, callback=None, **kw):
            seen["limit"] = kw.get("max_concurrent_prefetch_requests")
            open(local, "wb").close()

        def close(self):
            pass
    monkeypatch.setattr(paramiko.SFTPClient, "from_transport", staticmethod(lambda t: FakeSFTP()))

    class Job:
        class _S:
            def emit(self, *a):
                pass
        progress = finished = _S()
    page = pages.TransfersPage.__new__(pages.TransfersPage)
    pages.TransfersPage._transfer(page, {"cancel": False, "obj": Job()}, None, "down", tmp_path / "f.bin", "/f.bin", False)
    assert seen["limit"] == 64


def test_download_never_uses_the_shared_sftp_client_on_the_ui_thread(tray_app, ctx, sshd, tmp_path):
    """Regression: download_paths called sftp.stat() on the UI thread with the client the listing thread was using;
    paramiko's SFTPClient is not safe for concurrent requests, so the window could freeze forever."""
    import threading
    ctx.vault.unlock(MASTER)
    s = add_server(ctx, sshd, "dl")
    (sshd.root / "f.bin").write_bytes(os.urandom(200_000))
    (sshd.root / "folder").mkdir()
    (sshd.root / "folder" / "inner.txt").write_text("x")
    page = tray_app.window.pages["transfers"]
    page.open_for(s)
    assert G.wait_until(lambda: page.sftp is not None and page.remote.isEnabled())
    ui = threading.get_ident()
    real = page.sftp

    class Guard:
        def __getattr__(self, name):
            if threading.get_ident() == ui:
                raise AssertionError(f"sftp.{name} called on the UI thread")
            return getattr(real, name)
    page.sftp = Guard()
    out = tmp_path / "out"
    out.mkdir()
    page.set_local(str(out))
    page.download_paths(["/f.bin", "/folder"])              # file and folder: decided in the worker thread
    assert G.wait_until(lambda: (out / "f.bin").exists() and (out / "f.bin").stat().st_size == 200_000
                        and (out / "folder" / "inner.txt").exists(), 20)
    page.sftp = real
    page.close_sftp()
