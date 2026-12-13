"""Main window: sidebar navigation, lazily built page stack, lock screen, toast.

The window itself is created on demand by the app and released when it goes back to the tray. Pages are built the
first time they are shown and can be released individually (release_pages) while the window is hidden, so an open
terminal can stay alive while everything else is freed.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QMainWindow, QStackedWidget,
                               QVBoxLayout, QWidget)

from .. import APP_NAME
from .dialogs import UnlockPanel
from .native import parse_hotkey  # noqa: F401  (re-exported)
from .theme import THEME, app_icon
from .widgets import Toast, button, label

NAV = [("overview", "Overview", "home"), ("servers", "Servers", "servers"), ("favorites", "Favorites", "star"),
       ("sessions", "Active Sessions", "terminal"), ("tunnels", "Port Forwarding", "tunnel"),
       ("transfers", "File Transfers", "folder"), ("activity", "Activity", "history"),
       ("settings", "Settings", "settings")]


def _make_page(key: str, app) -> QWidget:
    if key == "settings":
        from .settings_page import SettingsPage
        return SettingsPage(app)
    from . import pages
    return {"overview": lambda: pages.OverviewPage(app), "servers": lambda: pages.ServersPage(app),
            "favorites": lambda: pages.ServersPage(app, True), "sessions": lambda: pages.SessionsPage(app),
            "tunnels": lambda: pages.TunnelsPage(app), "transfers": lambda: pages.TransfersPage(app),
            "activity": lambda: pages.ActivityPage(app)}[key]()


class LazyPages(dict):
    """pages[key] builds the page on first access; .get(key) and `key in pages` never build one."""

    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window

    def __missing__(self, key: str) -> QWidget:
        idx = [k for k, *_ in NAV].index(key)          # KeyError for unknown keys stays a KeyError-like error
        page = _make_page(key, self.window.app)
        stack = self.window.stack
        old = stack.widget(idx)
        current = stack.currentIndex() == idx
        stack.insertWidget(idx, page)
        stack.removeWidget(old)
        old.deleteLater()
        if current:
            stack.setCurrentIndex(idx)
        self[key] = page
        return page

    def release(self, key: str) -> bool:
        page = super().pop(key, None)
        if page is None:
            return False
        idx = self.window.stack.indexOf(page)
        self.window.stack.insertWidget(idx, QWidget())
        self.window.stack.removeWidget(page)
        if hasattr(page, "release"):
            page.release()
        page.setParent(None)
        page.deleteLater()
        return True


class MainWindow(QMainWindow):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon(False, THEME.accent))
        self.setMinimumSize(900, 600)
        self.resize(1240, 800)
        root = QWidget()
        self.setCentralWidget(root)
        self.root_stack = QStackedWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.root_stack)

        # ---------------- unlocked UI
        main = QWidget()
        h = QHBoxLayout(main)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QFrame()
        side.setProperty("role", "sidebar")
        side.setFixedWidth(220)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(10, 14, 10, 12)
        brand = QHBoxLayout()
        ic = label()
        ic.setPixmap(app_icon(False, THEME.accent).pixmap(24, 24))
        brand.addWidget(ic)
        brand.addWidget(label(f"<b>{APP_NAME}</b>"))
        brand.addStretch()
        sl.addLayout(brand)
        sl.addSpacing(8)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setAccessibleName("Navigation")
        for key, text, icon in NAV:
            it = QListWidgetItem(THEME.icon(icon), text)
            it.setData(Qt.ItemDataRole.UserRole, key)
            it.setSizeHint(QSize(0, 34))
            self.nav.addItem(it)
        sl.addWidget(self.nav, 1)
        self.lock_btn = button("Lock vault", "lock", tip="Lock the vault using your Security settings",
                               slot=app.lock)
        sl.addWidget(self.lock_btn)
        h.addWidget(side)

        self.stack = QStackedWidget()
        h.addWidget(self.stack, 1)
        self.pages = LazyPages(self)
        for _ in NAV:
            self.stack.addWidget(QWidget())               # placeholders; real pages are built when first shown
        self.nav.currentRowChanged.connect(self._nav_changed)
        self.root_stack.addWidget(main)

        # ---------------- lock screen
        self.lock_panel = UnlockPanel(app)
        self.lock_panel.unlocked.connect(app.on_unlocked)
        self.root_stack.addWidget(self.lock_panel)

        self.toast = Toast(root)
        self.shortcuts: list[QShortcut] = []
        self._landing = app.ctx.settings.landing_page
        self._nav_ready = False

    # ------------------------------------------------------------- pages
    def show_page(self, key: str):
        for i, (k, *_) in enumerate(NAV):
            if k == key:
                self._nav_ready = True
                if self.nav.currentRow() == i:
                    self._nav_changed(i)
                else:
                    self.nav.setCurrentRow(i)
                return

    def release_pages(self, keep: set[str] = frozenset()) -> list[str]:
        """Free every built page except `keep` (used while the window is hidden). Returns the released keys."""
        out = [k for k in list(self.pages) if k not in keep and self.pages.release(k)]
        return out

    def current_key(self) -> str:
        return NAV[max(0, self.nav.currentRow())][0]

    def _nav_changed(self, i: int):
        if i < 0:
            return
        key = NAV[i][0]
        if self.root_stack.currentIndex() != 0 or not self.isVisible():
            self.stack.setCurrentIndex(i)        # build later, when actually shown unlocked
            return
        self.pages[key]                          # build on first visit
        self.stack.setCurrentIndex(i)
        self.refresh_page(key)

    def refresh_page(self, key: str | None = None):
        key = key or self.current_key()
        p = self.pages.get(key)                  # never builds a page just to refresh it
        if p is not None and hasattr(p, "refresh") and self.app.ctx.vault.is_initialized():
            p.refresh()

    def _ensure_current_page(self):
        if self.root_stack.currentIndex() == 0 and self.isVisible():
            if not self._nav_ready:
                self.show_page(self._landing)
            else:
                self._nav_changed(self.nav.currentRow())

    def set_locked(self, locked: bool):
        if locked:
            self.lock_panel.refresh()
            self.root_stack.setCurrentWidget(self.lock_panel)
            QTimer.singleShot(0, self.lock_panel.focus)
        else:
            self.root_stack.setCurrentIndex(0)
            self._ensure_current_page()
        self.setWindowIcon(app_icon(locked, THEME.accent))

    # --------------------------------------------------------- shortcuts
    def apply_shortcuts(self):
        for sc in self.shortcuts:
            sc.setEnabled(False)
            sc.deleteLater()
        self.shortcuts = []
        g = self.app.ctx.settings
        for seq, fn in ((g.shortcut_quick_connect, self.app.quick_connect), (g.shortcut_lock, self.app.lock),
                        (g.shortcut_new_server, self.app.add_server),
                        (g.shortcut_next_session, lambda: self._sessions_do("cycle", 1)),
                        (g.shortcut_prev_session, lambda: self._sessions_do("cycle", -1)),
                        (g.shortcut_close_session, lambda: self._sessions_do("close_current"))):
            if seq:
                sc = QShortcut(QKeySequence(seq), self)
                sc.setContext(Qt.ShortcutContext.WindowShortcut)
                sc.activated.connect(fn)
                self.shortcuts.append(sc)

    def _sessions_do(self, name: str, *args):
        sp = self.pages.get("sessions")       # no sessions page yet means there is nothing to cycle or close
        if sp is not None:
            getattr(sp, name)(*args)

    # ------------------------------------------------------------ window
    def closeEvent(self, e):
        if self.app.ctx.settings.close_to_tray and self.app.tray_available() and not self.app.quitting:
            e.ignore()
            self.hide()
            self.app.hint_tray_once()
            return
        if not self.app.quitting:
            e.ignore()
            self.app.exit()
            return
        e.accept()

    def showEvent(self, e):
        super().showEvent(e)
        self.app.window_shown()
        QTimer.singleShot(0, self._ensure_current_page)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.app.window_hidden()

    def changeEvent(self, e):
        if e.type() == e.Type.WindowStateChange and self.isMinimized() and self.app.ctx.settings.minimize_to_tray \
                and self.app.tray_available():
            QTimer.singleShot(0, self.hide)
        super().changeEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.toast.isVisible():
            self.toast.reposition()

    def bring_to_front(self):
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        try:  # Windows only lets the foreground process steal focus; ask politely.
            ctypes.windll.user32.SetForegroundWindow(wintypes.HWND(int(self.winId())))
        except OSError:
            pass
