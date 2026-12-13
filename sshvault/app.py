"""SSH Vault desktop application: tray, single instance, IPC server, timers and app-level actions."""
from __future__ import annotations

import argparse
import ctypes
import hmac
import json
import os
import secrets
import shutil
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QMimeData, QObject, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import APP_ID, APP_NAME, __version__, paths
from .core import backup
from .core.context import AppContext
from .core.models import AUTH_PASSWORD, Server
from .core.vault import record_from

MUTEX_NAME = "SSHVault-SingleInstance"
RELEASE_DELAY_MS = 10_000      # free the window this long after it goes to the tray
STARTUP_TRIM_MS = 10_000       # after a tray start, trim the working set once
TICKET_TTL = 60.0


# ---------------------------------------------------------------- single instance
class _Mutex:
    """Named mutex: lets the installer detect a running copy (Inno Setup AppMutex)."""

    def __init__(self):
        k32 = ctypes.windll.kernel32
        k32.CreateMutexW.restype = wintypes.HANDLE
        # One instance per data folder: the default folder keeps the plain name, a custom SSHVAULT_HOME or portable
        # folder gets its own, so an isolated copy (tests, portable) never hands off to the installed one.
        from .win import ipc
        name = MUTEX_NAME if not os.environ.get("SSHVAULT_HOME") and not paths.is_portable() \
            else MUTEX_NAME + "-" + ipc.pipe_name()
        self.handle = k32.CreateMutexW(None, False, name)
        self.already = ctypes.GetLastError() == 183   # ERROR_ALREADY_EXISTS


# -------------------------------------------------------------------- IPC server
class IpcServer(QObject):
    def __init__(self, app: "VaultApp"):
        super().__init__()
        from .win import ipc
        self.app = app
        self.token = ipc.new_token()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        name = ipc.pipe_name()
        if not self.server.listen(name):
            QLocalServer.removeServer(name)
            self.server.listen(name)
        self.server.newConnection.connect(self._accept)
        self.buffers: dict[QLocalSocket, bytes] = {}

    def _accept(self):
        while self.server.hasPendingConnections():
            s = self.server.nextPendingConnection()
            self.buffers[s] = b""
            s.readyRead.connect(lambda s=s: self._read(s))
            s.disconnected.connect(lambda s=s: (self.buffers.pop(s, None), s.deleteLater()))

    def _read(self, s: QLocalSocket):
        buf = self.buffers.get(s, b"") + bytes(s.readAll())
        if len(buf) > 65536:
            s.abort()
            return
        self.buffers[s] = buf
        if b"\n" not in buf:
            return
        line = buf.split(b"\n", 1)[0]
        self.buffers[s] = b""
        try:
            req = json.loads(line)
            ok = isinstance(req, dict) and hmac.compare_digest(str(req.get("token", "")), self.token)
        except ValueError:
            ok = False
        if not ok:
            self._reply(s, {"ok": False, "error": "unauthorised"})
            return
        # Defer: handlers may show dialogs (nested event loop) and must not run inside readyRead.
        QTimer.singleShot(0, lambda: self._reply(s, self.app.handle_ipc(req)))

    @staticmethod
    def _reply(s: QLocalSocket, obj: dict):
        if s.state() != QLocalSocket.LocalSocketState.ConnectedState:
            return
        s.write((json.dumps(obj) + "\n").encode())
        s.flush()
        s.disconnectFromServer()


# ------------------------------------------------------------------------- app
class VaultApp(QObject):
    lock_changed = Signal(bool)
    health_done = Signal(object, object)
    test_done = Signal(str, str)

    def __init__(self, qapp: QApplication, ctx: AppContext, background: bool):
        super().__init__()
        from .ui.bridge import GuiPrompter, UiBridge
        from .ui.native import NativeHost
        self.qapp, self.ctx = qapp, ctx
        # Created on demand (see the `window` and `sessions` properties): a tray-only start builds neither.
        self._window = None
        self._sessions = None
        self.quitting = False
        self.tickets: dict[str, tuple[str, float]] = {}
        self._tray_hinted = False
        self._clip_secret: str | None = None
        self.apply_theme(initial=True)
        self.bridge = UiBridge()
        self.prompter = GuiPrompter(self.bridge, self._visible_window)
        self.native = NativeHost(self.quick_connect, self._session_locked)
        self.health_done.connect(lambda cb, res: cb(res))
        self.test_done.connect(self.toast)
        ctx.vault.on_lock_change(lambda unlocked: self.lock_changed.emit(not unlocked))
        self.lock_changed.connect(self._lock_changed)

        self.tray = QSystemTrayIcon(self)
        self.tray.setToolTip(APP_NAME)
        self.tray_menu = QMenu()
        self.tray_menu.aboutToShow.connect(self._build_tray_menu)
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._tray_activated)
        self._update_tray_icon()
        self.tray.show()

        self.ipc = IpcServer(self)
        self._register_hotkey()

        # Timers are event-driven or long single shots; nothing polls while the app sits in the tray.
        # auto-lock: one single-shot timer aimed at the moment the idle limit can be reached (re-aimed on wake-up)
        self._unlocked_since = time.monotonic() if ctx.vault.is_unlocked else None
        self.idle_timer = QTimer(self, singleShot=True, timeout=self._check_idle)
        self.idle_timer.setTimerType(Qt.TimerType.PreciseTimer)
        # release the window and its pages a little after it goes back to the tray
        self.release_timer = QTimer(self, singleShot=True, interval=RELEASE_DELAY_MS, timeout=self.release_gui)
        self.backup_timer = QTimer(self, interval=3600_000, timeout=self._auto_backup)
        self.backup_timer.start()
        self.health_timer = QTimer(self, timeout=lambda: self.run_health_checks(self._health_bg))
        self.clip_timer = QTimer(self, singleShot=True, timeout=self._clear_clipboard)
        qapp.aboutToQuit.connect(self._shutdown)

        try:
            from .win import startup
            startup.repair_if_stale(ctx.settings.launch_at_login)
        except OSError:
            pass
        if ctx.settings.cli_enabled:
            try:
                ctx.sync_aliases()
            except OSError:
                pass

        self._schedule_idle_check()
        if not background or not ctx.vault.is_initialized() or not ctx.settings.start_minimized \
                or not self.tray_available():
            self.window.bring_to_front()
        QTimer.singleShot(1500, self._auto_backup)
        if self._window is None:
            # Tray start: return pages touched only while starting (imports, startup checks) to Windows once.
            QTimer.singleShot(STARTUP_TRIM_MS, lambda: self._window is None and trim_memory())
        if ctx.legacy_imported:
            QTimer.singleShot(400, self._legacy_notice)

    # --------------------------------------------------- on-demand objects
    @property
    def window(self):
        """The main window, built on first use (tray-only operation never builds it)."""
        if self._window is None:
            from .ui.main_window import MainWindow
            w = MainWindow(self)
            self._window = w
            w.apply_shortcuts()
            w.set_locked(not self.ctx.vault.is_unlocked)
        return self._window

    def _visible_window(self):
        w = self._window
        return w if w is not None and w.isVisible() else None

    @property
    def sessions(self):
        """SSH connection/session manager, created (and paramiko imported) on the first connection."""
        if self._sessions is None:
            from .ui.sessions import SessionManager
            m = SessionManager(self.ctx, self.prompter, self.ensure_unlocked)
            m.session_created.connect(self._session_created)
            m.changed.connect(self._sessions_changed)
            m.policy_ended.connect(self._release_transfer)
            m.message.connect(lambda t, k: self.toast(t, k))
            self._sessions = m
        return self._sessions

    # Read-only views used by pages and the tray: they never create the session manager (or load paramiko).
    def alive_sessions(self) -> list:
        return [x for x in self._sessions.sessions if x.alive] if self._sessions is not None else []

    def connections(self) -> list:
        return list(self._sessions.connections.values()) if self._sessions is not None else []

    def tunnel_state(self, t) -> str:
        return self._sessions.tunnel_state(t) if self._sessions is not None else "stopped"

    def window_shown(self):
        self.release_timer.stop()
        if self.ctx.settings.health_checks and not self.health_timer.isActive():
            self.schedule_health()
            QTimer.singleShot(1500, lambda: self._visible_window() and self.run_health_checks(self._health_bg))

    def window_hidden(self):
        self.health_timer.stop()             # reachability checks only matter while someone can see them
        if not self.quitting:
            self.release_timer.start()

    def release_gui(self):
        """Free the window (or every page not in use) while the app sits in the tray. Sessions stay connected."""
        w = self._window
        if w is None or w.isVisible() or self.quitting:
            return
        if QApplication.activeModalWidget() or QApplication.activePopupWidget():
            self.release_timer.start()       # a dialog is open; try again later
            return
        keep = {k for k in ("sessions", "transfers") if (p := w.pages.get(k)) is not None and p.busy()}
        if keep:
            w.release_pages(keep)            # an open terminal or transfer keeps the window and that page only
        else:
            self._window = None
            w.toast.hide()
            w.setParent(None)
            w.deleteLater()
        QTimer.singleShot(250, trim_memory)

    # ------------------------------------------------------------ helpers
    def toast(self, text: str, kind: str = "info"):
        w = self._visible_window()
        if w is not None:
            w.toast.show_message(text, kind)
        elif kind in ("error", "warning"):
            self.tray.showMessage(APP_NAME, text, QSystemTrayIcon.MessageIcon.Warning, 6000)

    def tray_available(self) -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def hint_tray_once(self):
        if not self._tray_hinted:
            self._tray_hinted = True
            self.tray.showMessage(APP_NAME, "SSH Vault is still running in the notification area. Right-click the "
                                  "icon for Quick Connect or Exit.", QSystemTrayIcon.MessageIcon.Information, 4000)

    def show_window(self, page: str | None = None):
        self.window.bring_to_front()
        if page:
            self.window.show_page(page)

    def apply_theme(self, initial: bool = False):
        from .ui.theme import THEME
        g = self.ctx.settings
        THEME.apply(self.qapp, g.theme, g.accent, g.font_size, g.density, g.animations)
        if not initial:
            self.toast("Appearance updated. Some icons refresh after restarting SSH Vault.", "success")

    def apply_terminal_settings(self):
        sp = self._window.pages.get("sessions") if self._window is not None else None
        if sp is None:
            return
        for i in range(sp.tabs.count()):
            sp.tabs.widget(i).apply_settings()

    def apply_shortcuts(self):
        if self._window is not None:
            self._window.apply_shortcuts()
        self._register_hotkey()

    def _register_hotkey(self):
        seq = self.ctx.settings.hotkey_quick_connect
        if not self.native.register_hotkey(seq) and seq and QGuiApplication.platformName() == "windows":
            from .ui.native import parse_hotkey
            if parse_hotkey(seq):
                self.toast(f"The global shortcut {seq} is used by another program. Change it in Settings > Shortcuts.",
                           "warning")

    def _session_locked(self):
        if self.ctx.settings.lock_on_session_lock:
            self.lock(reason="Windows session locked")

    def reset_idle(self):
        self._schedule_idle_check()   # auto-lock setting changed: re-aim the timer

    def data_changed(self):
        if self.ctx.settings.cli_enabled:
            try:
                self.ctx.sync_aliases()
            except OSError as e:
                self.toast(f"Terminal commands not updated: {e}", "warning")
        if self._window is not None:
            self._window.refresh_page()

    # ----------------------------------------------------------- locking
    def ensure_unlocked(self, reason: str = "") -> bool:
        if self.ctx.vault.is_unlocked:
            return True
        from .ui.dialogs import UnlockDialog
        d = UnlockDialog(self, self._visible_window(), reason)
        d.raise_()
        d.activateWindow()
        ok = d.exec() == d.DialogCode.Accepted
        if ok:
            self.on_unlocked()
        return ok and self.ctx.vault.is_unlocked

    def on_unlocked(self):
        if self._window is not None:
            self._window.set_locked(False)
        self._update_tray_icon()

    def lock(self, reason: str = ""):
        if not self.ctx.vault.is_unlocked:
            return
        self.ctx.vault.lock()
        self.ctx.log.add("lock", detail=reason)
        self._clear_clipboard()
        if reason:
            self.tray.showMessage(APP_NAME, f"Vault locked: {reason}.", QSystemTrayIcon.MessageIcon.Information, 2500)

    def _disconnect_integrated(self):
        if self._sessions is not None:
            self._sessions.disconnect_all(event="session_revoked")

    def lock_and_disconnect(self, reason=""):
        self.tickets.clear()
        already_locked = not self.ctx.vault.is_unlocked
        self.lock(reason)
        if already_locked or not self.ctx.settings.disconnect_on_lock:
            self._disconnect_integrated()

    def _confirm_disconnect(self):
        if QMessageBox.question(self._visible_window(), "Lock and disconnect",
                                "Close all integrated sessions and tunnels? Transfers will be interrupted. "
                                "External terminals will remain open.", QMessageBox.StandardButton.Yes |
                                QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.lock_and_disconnect()

    def _lock_changed(self, locked: bool):
        if locked:
            self.tickets.clear()
            self._unlocked_since = None
            if self.ctx.settings.disconnect_on_lock:
                self._disconnect_integrated()
        elif self._unlocked_since is None:
            self._unlocked_since = time.monotonic()
        if self._window is not None:
            self._window.set_locked(locked)
        self._update_tray_icon()
        self._schedule_idle_check()

    def _update_tray_icon(self):
        from .ui.theme import THEME, app_icon
        locked = not self.ctx.vault.is_unlocked
        self.tray.setIcon(app_icon(locked, THEME.accent))
        self.tray.setToolTip(f"{APP_NAME} — {'locked' if locked else 'unlocked'}")

    def _unlock_remaining(self):
        minutes = self.ctx.settings.max_unlock_minutes
        if minutes and self._unlocked_since is not None:
            return self._unlocked_since + minutes * 60 - time.monotonic()
        return None

    def _schedule_idle_check(self):
        """One timer handles inactivity and maximum unlock time, including idle-lock off."""
        self.idle_timer.stop()
        if not self.ctx.vault.is_unlocked or self.quitting:
            return
        mins = self.ctx.settings.auto_lock_minutes
        delays = [max(5.0, mins * 60 - idle_seconds()) + 0.25] if mins else []
        remaining = self._unlock_remaining()
        if remaining is not None:
            delays.append(remaining)
        if delays:
            self.idle_timer.start(max(1, int(min(delays) * 1000)))

    def _check_idle(self):
        mins = self.ctx.settings.auto_lock_minutes
        if not self.ctx.vault.is_unlocked:
            return
        remaining = self._unlock_remaining()
        if remaining is not None and remaining <= 0:
            self.lock(reason="maximum unlock time reached")
        elif mins and idle_seconds() >= mins * 60:
            self.lock(reason=f"no activity for {mins} min")
        else:
            self._schedule_idle_check()

    def confirm_master(self, parent, text: str) -> bool:
        from .ui.dialogs import ConfirmMasterDialog
        return ConfirmMasterDialog(self, parent, text).exec() == ConfirmMasterDialog.DialogCode.Accepted

    def change_master(self):
        if not self.ensure_unlocked("Unlock to change the master password."):
            return
        from .ui.dialogs import ChangeMasterDialog
        d = ChangeMasterDialog(self, self.window)
        if not d.exec():
            return
        r = d.result_info
        self.tickets.clear()               # outstanding terminal tickets were issued under the old password
        self._clear_clipboard()
        lines = ["Your master password was changed."]
        if r["rotated"]:
            lines.append(f"All {r['secrets']} saved secrets were re-encrypted with a new key, so older copies of the "
                         "vault file cannot reveal them with the old password.")
        lines.append("Key derivation: " + ("strong (256 MiB)" if r["profile"] == "high" else "standard (64 MiB)") + ".")
        if r.get("deleted_copies"):
            lines.append(f"{r['deleted_copies']} older vault copies were deleted.")
        lines.append("\nExported .vault backups keep their own backup password. Create a new backup now?")
        if QMessageBox.question(self.window, "Master password changed", "\n".join(lines)) \
                == QMessageBox.StandardButton.Yes:
            self.create_backup()

    # -------------------------------------------------------------- tray
    def _tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            w = self._visible_window()
            if w is not None and not w.isMinimized() and reason == QSystemTrayIcon.ActivationReason.Trigger \
                    and w.isActiveWindow():
                w.hide()
            else:
                self.show_window()

    def _build_tray_menu(self):
        from .ui.theme import THEME
        m = self.tray_menu
        m.clear()
        m.addAction(THEME.icon("home"), f"Open {APP_NAME}", self.show_window)
        m.addAction(THEME.icon("flash"), "Quick Connect…", self.quick_connect)
        servers = self.ctx.vault.list_servers() if self.ctx.vault.is_initialized() else []
        fav = m.addMenu(THEME.icon("star"), "Favorite Servers")
        favs = [s for s in servers if s.favorite]
        for s in favs[:20]:
            fav.addAction(s.name, lambda s=s: self.connect_server(s))
        if not favs:
            fav.addAction("No favorites yet").setEnabled(False)
        rec = m.addMenu(THEME.icon("clock"), "Recent Connections")
        recent = sorted([s for s in servers if s.last_connected], key=lambda s: s.last_connected, reverse=True)[:10]
        for s in recent:
            rec.addAction(s.name, lambda s=s: self.connect_server(s))
        if not recent:
            rec.addAction("No recent connections").setEnabled(False)
        act = m.addMenu(THEME.icon("terminal"), "Active Sessions")
        conns = self._sessions.active_connections() if self._sessions is not None else []
        for c in conns:
            sub = act.addMenu(c.server.name)
            sub.addAction("Show", lambda c=c: (self.show_window("sessions"),
                                               self.window.pages["sessions"].focus_server(c.server.id)))
            sub.addAction("Disconnect", lambda c=c: self.disconnect_server(c.server.id))
        if not conns:
            act.addAction("No active sessions").setEnabled(False)
        m.addSeparator()
        if self.ctx.vault.is_unlocked:
            m.addAction(THEME.icon("lock"), "Lock Vault", self.lock)
        else:
            m.addAction(THEME.icon("unlock"), "Unlock Vault…", lambda: self.ensure_unlocked())
        if conns:
            m.addAction(THEME.icon("lock"), "Lock and disconnect…", self._confirm_disconnect)
        m.addAction(THEME.icon("settings"), "Settings", lambda: self.show_window("settings"))
        m.addSeparator()
        m.addAction(THEME.icon("cancel"), "Exit", self.exit)

    # ------------------------------------------------------------- servers
    def quick_connect(self):
        if not self.ctx.vault.is_initialized():
            self.show_window()
            return
        from .ui.dialogs import QuickConnect
        d = QuickConnect(self, None)
        screen = QGuiApplication.screenAt(QGuiApplication.primaryScreen().geometry().center()) or \
            QGuiApplication.primaryScreen()
        g = screen.availableGeometry()
        d.adjustSize()
        d.move(g.center().x() - d.width() // 2, g.top() + g.height() // 5)
        d.raise_()
        d.activateWindow()
        d.exec()

    def add_server(self):
        if not self.ensure_unlocked():
            return
        from .ui.server_editor import ServerEditor
        self.show_window()
        d = ServerEditor(self.window, self)
        if d.exec():
            self.toast(f"{d.saved.name} added. Type its command or double-click it to connect.", "success")
            self.data_changed()

    def edit_server(self, s: Server):
        if not self.ensure_unlocked():
            return
        from .ui.server_editor import ServerEditor
        d = ServerEditor(self.window, self, s)
        if d.exec():
            self.toast("Changes saved.", "success")
            self.data_changed()

    def duplicate_server(self, s: Server):
        if not self.ensure_unlocked():
            return
        n = self.ctx.vault.duplicate(s.id)
        self.ctx.log.add("server_added", n.alias, f"copy of {s.alias}")
        self.data_changed()
        self.edit_server(n)

    def toggle_favorite(self, s: Server, value: bool | None = None):
        self.ctx.vault.set_favorite(s.id, (not s.favorite) if value is None else value)
        if self._window is not None:
            self._window.refresh_page()

    def bulk_edit(self, servers: list[Server]):
        if not self.ensure_unlocked():
            return
        from .ui.dialogs import BulkEditDialog
        if BulkEditDialog(self, self.window, servers).exec():
            self.toast(f"{len(servers)} servers updated.", "success")
            self.data_changed()

    def delete_servers(self, servers: list[Server]):
        if not servers:
            return
        names = "\n".join(s.name for s in servers[:12]) + ("\n…" if len(servers) > 12 else "")
        box = QMessageBox(QMessageBox.Icon.Warning, "Delete servers" if len(servers) > 1 else "Delete server",
                          f"Delete {len(servers)} server{'s' * (len(servers) > 1)}?\n\n{names}\n\nSaved passwords, keys "
                          "and port forwards for these servers are removed. Open sessions are disconnected.",
                          parent=self.window)
        delete = box.addButton("Delete", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not delete:
            return
        for s in servers:
            self.disconnect_server(s.id, quiet=True)
        self.ctx.vault.delete_servers([s.id for s in servers])
        for s in servers:
            self.ctx.log.add("server_deleted", s.alias)
        self.toast(f"Deleted {len(servers)} server{'s' * (len(servers) > 1)}.", "success")
        self.data_changed()

    def import_wizard(self, path: Path | None = None):
        if not self.ensure_unlocked():
            return
        from .ui.dialogs import ImportWizard
        ImportWizard(self, self.window, path).exec()
        self.data_changed()

    def create_backup(self):
        if not self.ensure_unlocked():
            return
        from .ui.dialogs import BackupDialog
        d = BackupDialog(self, self.window)
        if d.exec():
            self.toast(f"Backup saved and verified: {Path(d.saved_path).name}", "success")

    def restore_backup(self, path: Path | None = None):
        if not self.ensure_unlocked():
            return
        from PySide6.QtWidgets import QFileDialog
        from .ui.dialogs import RestoreDialog
        if path is None:
            p, _ = QFileDialog.getOpenFileName(self.window, "Restore backup", str(self.ctx.backup_dir),
                                               "SSH Vault backups (*.vault *.vaultdb *.sshmgr);;All files (*)")
            if not p:
                return
            path = Path(p)
        d = RestoreDialog(self, self.window, path)
        if d.exec():
            r = d.result
            self.toast(f"Restored: {len(r['added'])} added, {len(r['updated'])} replaced, "
                       f"{len(r['skipped'])} kept.", "success")
            self.data_changed()

    # ---------------------------------------------------------- clipboard
    def copy_text(self, text: str, msg: str = "Copied", secret: bool = False):
        md = QMimeData()
        md.setText(text)
        if secret:
            # Ask Windows not to keep this in clipboard history or sync it to the cloud.
            md.setData('application/x-qt-windows-mime;value="ExcludeClipboardContentFromMonitorProcessing"', b"\x00")
            md.setData('application/x-qt-windows-mime;value="CanIncludeInClipboardHistory"', b"\x00\x00\x00\x00")
            md.setData('application/x-qt-windows-mime;value="CanUploadToCloudClipboard"', b"\x00\x00\x00\x00")
            self._clip_secret = text
            secs = self.ctx.settings.clipboard_clear_seconds
            if secs:
                self.clip_timer.start(secs * 1000)
                msg += f" — clears in {secs} s"
        QGuiApplication.clipboard().setMimeData(md)
        self.toast(msg, "success")

    def _clear_clipboard(self):
        cb = QGuiApplication.clipboard()
        if self._clip_secret is not None and cb.text() == self._clip_secret:
            cb.clear()
        self._clip_secret = None

    def copy_password(self, s: Server):
        if not self.ensure_unlocked():
            return
        if self.ctx.settings.reveal_needs_master and not self.confirm_master(
                self._visible_window(), f"Enter your master password to copy the password of {s.name}."):
            return
        sec = self.ctx.vault.get_secrets(s.id)
        if s.auth_type != AUTH_PASSWORD or not sec.secret:
            self.toast("No saved password for this server.", "warning")
            return
        self.copy_text(sec.secret.decode("utf-8", "replace"), "Password copied", secret=True)

    # --------------------------------------------------------- connecting
    def connect_server(self, s: Server | None, external: bool | None = None):
        if s is None:
            return
        method = self.ctx.effective(s)["method"]
        use_external = external if external is not None else method == "external"
        self.ctx.settings.push_recent(s.alias)
        self.ctx.save_settings()
        if use_external:
            self._connect_external(s)
            return
        sp = self.window.pages["sessions"]
        self.show_window("sessions")
        self.sessions.open_terminal(s)
        del sp

    def _session_created(self, sess):
        self.window.pages["sessions"].add_session(sess)

    def _sessions_changed(self):
        w = self._window
        if w is None:
            return
        if not w.isVisible() and not self.quitting:
            self.release_timer.start()       # the last session may have ended while in the tray: free the rest
        sp = w.pages.get("sessions")
        if sp is not None:
            sp.refresh_list()
        if w.current_key() in ("overview", "tunnels"):
            w.refresh_page()

    def _connect_external(self, s: Server):
        if s.options.integrated_only:
            self.ctx.log.add("access_denied", s.alias, "integrated only", "warning")
            self.toast("This server allows integrated connections only.", "warning")
            return
        if not self.ensure_unlocked(f"Unlock to connect to {s.name}."):
            return
        from .ssh.external import launch_terminal
        self._expire_tickets()
        ticket = secrets.token_urlsafe(24)
        self.tickets[ticket] = (s.alias, time.monotonic() + TICKET_TTL)
        kind = self.ctx.effective(s)["terminal"]
        try:
            launch_terminal(kind, s.alias, s.name, ticket, self.ctx.settings.custom_terminal)
        except OSError as e:
            self.tickets.pop(ticket, None)
            self.toast(f"Could not open the terminal: {e}", "error")

    def _expire_tickets(self):
        now = time.monotonic()
        for t, (_, exp) in list(self.tickets.items()):
            if exp <= now:
                del self.tickets[t]

    def _release_transfer(self, sid: int):
        tp = self._window.pages.get("transfers") if self._window is not None else None
        if tp is not None and ((tp.conn is not None and tp.conn.server.id == sid) or tp.pending_sid == sid):
            tp.close_sftp()
            tp.connect_btn.setEnabled(True)
            tp.state.setText("Not connected")

    def disconnect_server(self, sid: int, quiet: bool = False):
        w = self._window
        sp = w.pages.get("sessions") if w is not None else None
        if sp is not None:
            for tab in sp.tabs_for(sid):
                sp.tabs.removeTab(sp.tabs.indexOf(tab))
                self.sessions.close_session(tab.sess)
                tab.deleteLater()
            if not sp.tabs.count():
                sp.right.setCurrentIndex(0)
        self._release_transfer(sid)
        if self._sessions is not None:
            self._sessions.disconnect(sid)
        if w is not None and not w.isVisible() and not self.quitting:
            self.release_timer.start()

    def open_sftp(self, s: Server):
        self.show_window("transfers")
        self.window.pages["transfers"].open_for(s)

    def test_connection(self, s: Server):
        if not self.ensure_unlocked():
            return
        from .ssh import client as sshc
        try:
            tgt = self.ctx.target_for(s)
        except Exception as e:  # noqa: BLE001
            self.toast(str(e), "error")
            return
        self.toast(f"Testing {s.name}…")

        def work():
            t0 = time.perf_counter()
            try:
                t = sshc.open_transport(tgt, self.ctx.hostkeys, self.prompter)
                sshc.close_transport(t)
                self.test_done.emit(f"{s.name}: connected and signed in ({(time.perf_counter() - t0) * 1000:.0f} ms).",
                                    "success")
            except sshc.SSHVaultError as e:
                self.test_done.emit(f"{s.name}: {e}", "error")
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------- health checks
    def run_health_checks(self, callback):
        from .cli import check_port
        servers = self.ctx.vault.list_servers()

        def work():
            res, lock = {}, threading.Lock()

            def one(s):
                r = check_port(s.host, s.port, 3.0)
                with lock:
                    res[s.alias] = r
            ths = [threading.Thread(target=one, args=(s,), daemon=True) for s in servers]
            for t in ths:
                t.start()
            for t in ths:
                t.join()
            self.health_done.emit(callback, res)
        threading.Thread(target=work, daemon=True).start()

    def _health_bg(self, res):
        self.last_health = res
        w = self._window
        if w is None:
            return
        for key in ("servers", "favorites"):
            p = w.pages.get(key)
            if p is not None:
                p.health = res
        w.refresh_page()

    def schedule_health(self):
        """Background reachability checks run only while the window is visible (no network polling from the tray)."""
        g = self.ctx.settings
        if g.health_checks and self._visible_window() is not None:
            self.health_timer.start(g.health_check_minutes * 60_000)
        else:
            self.health_timer.stop()

    # ------------------------------------------------------------- backups
    def _auto_backup(self):
        g = self.ctx.settings
        if self.quitting or not self.ctx.vault.is_initialized() or not backup.auto_backup_due(g.auto_backup, g.last_auto_backup or 0):
            return
        try:
            p = backup.snapshot(self.ctx.vault, self.ctx.backup_dir, prefix="auto")
            backup.prune(self.ctx.backup_dir, g.backup_retention, prefix="auto")
            g.last_auto_backup = time.time()
            self.ctx.save_settings()
            self.ctx.log.add("backup", detail=f"automatic: {p.name}")
        except Exception as e:  # noqa: BLE001
            self.toast(f"Automatic backup failed: {e}", "warning")

    def _legacy_notice(self):
        QMessageBox.information(self._visible_window(), "Welcome to SSH Vault",
                                "Your servers from SSH Manager 0.1 were copied into SSH Vault. Unlock with your "
                                "existing master password.\n\nThe old vault file was not changed. You can remove the old "
                                "ssh-mgr commands in Settings > Command line.")

    # ----------------------------------------------------------------- IPC
    def handle_ipc(self, req: dict) -> dict:
        op = req.get("op")
        if op == "ping":
            return {"ok": True, "unlocked": self.ctx.vault.is_unlocked, "version": __version__}
        if op == "show":
            self.show_window()
            return {"ok": True}
        if op == "lock_disconnect":
            self.lock_and_disconnect(reason="requested from terminal")
            return {"ok": True}
        if op == "lock":
            self.lock(reason="requested from terminal")
            return {"ok": True}
        if op == "unlock":
            return {"ok": self.ensure_unlocked("Unlock requested from a terminal (sv unlock)."),
                    "error": "unlock was cancelled."}
        if op == "quit":   # used by the installer/uninstaller before replacing files
            self.quitting = True
            QTimer.singleShot(100, self.qapp.quit)
            return {"ok": True}
        if op == "get_launch":
            return self._ipc_launch(str(req.get("alias", "")), str(req.get("ticket", "")))
        return {"ok": False, "error": f"unknown request '{op}'"}

    def _ipc_launch(self, alias: str, ticket: str) -> dict:
        s = self.ctx.vault.get(alias)
        if s is None:
            return {"ok": False, "error": f"no server with the command '{alias}'"}
        self._expire_tickets()
        self._check_idle()
        if ticket:
            grant = self.tickets.pop(ticket, None)
            if not grant or grant[0] != s.alias or not self.ctx.vault.is_unlocked:
                self.ctx.log.add("access_denied", s.alias, "invalid launch approval", "warning")
                return {"ok": False, "error": "launch approval expired or invalid. Start a new connection."}
        else:
            policy = self.ctx.settings.cli_access
            if policy == "deny":
                self.ctx.log.add("access_denied", s.alias, "terminal access disabled", "warning")
                return {"ok": False, "error": "terminal access to the vault is turned off in Settings > Security."}
            if not self.ctx.vault.is_unlocked and not self.ensure_unlocked(
                    f"A terminal command wants to connect to {s.name}."):
                return {"ok": False, "error": "the vault is locked."}
            if policy == "confirm":
                self.window.bring_to_front()
                if QMessageBox.question(self.window, "Allow terminal connection",
                                        f"A terminal command wants to connect to {s.name} ({s.target}).\n\nAllow?") \
                        != QMessageBox.StandardButton.Yes:
                    return {"ok": False, "error": "refused in SSH Vault."}
        self._check_idle()
        if not self.ctx.vault.is_unlocked:
            return {"ok": False, "error": "the vault is locked."}
        if self.ctx.vault.get(alias) != s:
            return {"ok": False, "error": "server changed. Start a new connection."}
        try:
            tgt = self.ctx.target_for(s, external=True)
        except Exception as e:  # noqa: BLE001
            self.ctx.log.add("access_denied", s.alias, "external launch blocked", "warning")
            return {"ok": False, "error": str(e)}
        tunnels = [t for t in self.ctx.vault.list_tunnels(s.id) if t.auto_start] \
            if self.ctx.settings.auto_start_tunnels else []
        out = {"ok": True, "server": record_from(s, tgt.secrets, tunnels),
               "jump": record_from(tgt.jump.server, tgt.jump.secrets, []) if tgt.jump else None,
               "timeout": tgt.timeout, "keepalive": tgt.keepalive, "known_hosts": str(self.ctx.known_hosts_path)}
        self.ctx.log.add("cli_access", s.alias, "external terminal" if ticket else "terminal command")
        self.ctx.settings.push_recent(s.alias)
        self.ctx.save_settings()
        return out

    # ---------------------------------------------------------------- exit
    def exit(self):
        n = len([s for s in self._sessions.sessions if s.alive]) if self._sessions is not None else 0
        if n and self.ctx.settings.confirm_exit:
            self.window.bring_to_front()
            if QMessageBox.question(self.window, f"Exit {APP_NAME}",
                                    f"{n} session{'s' * (n != 1)} and any port forwards will be closed. Exit?") \
                    != QMessageBox.StandardButton.Yes:
                return
        self.quitting = True
        self.qapp.quit()

    def _shutdown(self):
        self.quitting = True
        for t in (self.idle_timer, self.backup_timer, self.health_timer, self.clip_timer, self.release_timer):
            t.stop()
        try:
            if self._sessions is not None:
                self._sessions.disconnect_all()
        except Exception:
            pass
        self.native.close_native()
        self._clear_clipboard()
        self.ctx.vault.lock(notify=False)
        try:
            from .win import ipc
            ipc.token_path().unlink(missing_ok=True)
        except OSError:
            pass
        self.tray.hide()

    def restart(self):
        import subprocess
        self.quitting = True
        self._shutdown()
        subprocess.Popen(paths.gui_command(), close_fds=True)
        self.qapp.quit()

    def reset_application(self):
        ctx = self.ctx
        try:
            final = backup.snapshot(ctx.vault, ctx.backup_dir, prefix="before-reset")
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self.window, "Reset", f"Could not save the final snapshot, nothing was deleted.\n\n{e}")
            return
        if self._sessions is not None:
            self._sessions.disconnect_all()
        from .win import cli_integration, startup
        try:
            cli_integration.remove_all(ctx.home)
            cli_integration.unregister_path(ctx.home)
            startup.disable()
        except OSError:
            pass
        ctx.vault.lock(notify=False)
        ctx.vault.close()
        vp = ctx.vault_path
        for p in (vp, vp.with_name(vp.name + "-wal"), vp.with_name(vp.name + "-shm"), ctx.known_hosts_path,
                  ctx.home / "log.key", ctx.home / "settings.json"):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        QMessageBox.information(self.window, "Reset", f"SSH Vault was reset. A final snapshot was saved to:\n{final}")
        self.restart()


# ------------------------------------------------------------------- Windows
def trim_memory():
    """Give freed memory back to Windows after the GUI was released (all memory stays usable; nothing is lost).

    gc + CRT heap compaction return freed blocks; trimming the working set lets Windows reclaim pages that are no
    longer touched (they come back from the standby list on demand, as Windows does for minimized windows).
    """
    import gc
    gc.collect()
    try:
        from PySide6.QtGui import QPixmapCache
        QPixmapCache.clear()
    except Exception:
        pass
    try:
        ctypes.CDLL("ucrtbase")._heapmin()
    except (OSError, AttributeError):
        pass
    try:
        k32 = ctypes.windll.kernel32
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.SetProcessWorkingSetSize.argtypes = [wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t]
        k32.SetProcessWorkingSetSize(k32.GetCurrentProcess(), ctypes.c_size_t(-1), ctypes.c_size_t(-1))
    except (OSError, AttributeError):
        pass


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float:
    lii = _LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(lii)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    return ((ctypes.windll.kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000.0


# ---------------------------------------------------------------- headless ops
def configure(opts: list[str]) -> int:
    """Used by the installer: --configure cli=on startup=on"""
    from .win import cli_integration, startup
    ctx = AppContext()
    for o in opts:
        k, _, v = o.partition("=")
        on = v.lower() in ("on", "1", "true", "yes")
        if k == "startup":
            (startup.enable if on else startup.disable)()
            ctx.settings.launch_at_login = on
        elif k == "cli":
            ctx.settings.cli_enabled = on
            if on:
                cli_integration.register_path(ctx.home)
                ctx.sync_aliases()
            else:
                cli_integration.remove_all(ctx.home)
                cli_integration.unregister_path(ctx.home)
    ctx.save_settings()
    ctx.vault.close()
    return 0


def uninstall_cleanup(delete_data: bool) -> int:
    """Used by the uninstaller. Removes commands, PATH entry and startup entry; data only if asked."""
    from .win import cli_integration, startup
    home = paths.data_dir()
    try:
        cli_integration.remove_all(home)
        cli_integration.unregister_path(home)
    except OSError:
        pass
    try:
        startup.disable()
    except OSError:
        pass
    if delete_data and home.exists():
        shutil.rmtree(home, ignore_errors=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="SSHVault")
    ap.add_argument("--background", action="store_true", help="start in the tray")
    ap.add_argument("--configure", nargs="*", metavar="KEY=on|off")
    ap.add_argument("--uninstall-cleanup", action="store_true")
    ap.add_argument("--delete-data", action="store_true")
    a, _ = ap.parse_known_args(argv)
    if a.configure is not None:
        return configure(a.configure)
    if a.uninstall_cleanup:
        return uninstall_cleanup(a.delete_data)

    from .win import ipc
    mutex = _Mutex()
    if mutex.already:
        # Another copy owns the mutex: bring it to the front (it may still be starting) and leave.
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if ipc.request("ping" if a.background else "show", wait_s=1) is not None:
                break
            time.sleep(0.25)
        return 0
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qapp = QApplication(sys.argv[:1])
    qapp.setApplicationName(APP_NAME)
    qapp.setApplicationVersion(__version__)
    qapp.setQuitOnLastWindowClosed(False)
    from .core.db import SchemaError
    try:
        ctx = AppContext()
    except SchemaError as e:
        QMessageBox.critical(None, APP_NAME, str(e))
        return 2
    app = VaultApp(qapp, ctx, a.background)
    app._mutex = mutex
    return qapp.exec()


if __name__ == "__main__":
    sys.exit(main())
