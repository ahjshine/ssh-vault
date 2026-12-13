"""Main window pages: Overview, Servers/Favorites, Sessions, Port forwarding, File transfers, Activity."""
from __future__ import annotations

import csv
import sqlite3
import stat
import threading
import time
from datetime import datetime
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QDir, QMimeData, QModelIndex, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDrag
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFileSystemModel, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMenu, QMessageBox, QProgressBar, QPushButton, QSplitter, QStackedWidget, QTabWidget,
                               QTableWidget, QTableWidgetItem, QTreeView, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from ..core.models import AUTH_LABELS, AUTH_PASSWORD, TUNNEL_KINDS, Server, Tunnel
from .theme import THEME
from .widgets import Card, EmptyState, SearchField, StatusDot, button, file_size, hline, label, tool

PREFETCH = 64   # SFTP download read-ahead: 64 requests x 32 KiB in flight, streamed to disk
MAX_DOWNLOAD_DEPTH = 64          # a malicious server can serve endlessly nested folders

_WIN_RESERVED = {"con", "prn", "aux", "nul", "conin$", "conout$"} | {f"{d}{i}" for d in ("com", "lpt") for i in range(10)}


def safe_local_name(name: str) -> str | None:
    """A remote file name that is safe to create inside a local folder, or None.

    Remote names are chosen by the server. On Windows '\\', ':' and drive prefixes are path syntax, '..' climbs
    out, 'name:stream' writes an alternate data stream, trailing dots/spaces are stripped by Windows and device
    names (CON, NUL, COM1...) are not files. Any of these is refused instead of rewritten."""
    if not name or name in (".", "..") or len(name) > 255:
        return None
    if any(c in '\\/:*?"<>|' or ord(c) < 32 or ord(c) == 127 for c in name):
        return None
    if name[-1] in ". " or name.split(".")[0].strip().lower() in _WIN_RESERVED:
        return None
    return name


def _inside(root: Path, p: Path) -> bool:
    try:
        return p.resolve().is_relative_to(root.resolve())
    except (OSError, ValueError):
        return False


def page_header(title: str, subtitle: str = "", right: list[QWidget] = ()) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 4)
    col = QVBoxLayout()
    col.setSpacing(2)
    col.addWidget(label(title, "title"))
    if subtitle:
        col.addWidget(label(subtitle, "muted", wrap=True))
    lay.addLayout(col, 1)
    for r in right:
        lay.addWidget(r, 0, Qt.AlignmentFlag.AlignBottom)
    return w


def page_layout(w: QWidget) -> QVBoxLayout:
    lay = QVBoxLayout(w)
    lay.setContentsMargins(28, 22, 28, 20)
    lay.setSpacing(14)
    return lay


def _ago(ts: str | None) -> str:
    if not ts:
        return "never"
    try:
        d = datetime.fromisoformat(ts.replace(" ", "T"))
    except ValueError:
        return ts
    s = (datetime.now() - d).total_seconds()
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 86400:
        return f"{int(s // 3600)} h ago"
    return d.strftime("%d %b %Y")


def _duration(secs: float) -> str:
    secs = int(secs)
    h, m = divmod(secs // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m {secs % 60:02d}s"


# =================================================================== Overview
class OverviewPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = page_layout(self)
        self.qc = button("Quick Connect…", "flash", "primary", slot=app.quick_connect,
                         tip=f"Search and connect ({app.ctx.settings.shortcut_quick_connect})")
        lay.addWidget(page_header("Overview", "Your servers at a glance.",
                                  [button("Add server", "add", slot=app.add_server), self.qc]))
        grid = QGridLayout()
        grid.setSpacing(12)
        self.metrics = {}
        for i, (key, text) in enumerate((("servers", "Servers"), ("favorites", "Favorites"),
                                         ("sessions", "Active sessions"), ("vault", "Vault"))):
            c = Card()
            v = label("0", "metric")
            c.lay.addWidget(label(text, "muted"))
            c.lay.addWidget(v)
            self.metrics[key] = v
            grid.addWidget(c, 0, i)
        lay.addLayout(grid)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.recent = self._list_card("Recent connections", row)
        self.favs = self._list_card("Favorites", row)
        lay.addLayout(row, 1)
        hc = Card()
        hr = QHBoxLayout()
        hr.addWidget(label("Reachability", "section"))
        hr.addStretch()
        self.hc_btn = button("Check now", "refresh", slot=self.check)
        hr.addWidget(self.hc_btn)
        hc.lay.addLayout(hr)
        self.hc_text = label("Checks whether each server's SSH port answers. Runs only when you ask, or on a schedule "
                             "if you turn it on in Settings > Connections.", "muted", wrap=True)
        hc.lay.addWidget(self.hc_text)
        lay.addWidget(hc)

    def _list_card(self, title: str, row: QHBoxLayout) -> QListWidget:
        c = Card()
        c.lay.addWidget(label(title, "section"))
        lw = QListWidget()
        lw.setStyleSheet("QListWidget { border: none; }")
        lw.itemActivated.connect(lambda it: self.app.connect_server(self.app.ctx.vault.get_by_id(it.data(Qt.ItemDataRole.UserRole))))
        lw.itemDoubleClicked.connect(lambda it: None)
        c.lay.addWidget(lw, 1)
        row.addWidget(c, 1)
        return lw

    def refresh(self):
        ctx = self.app.ctx
        servers = ctx.vault.list_servers()
        self.metrics["servers"].setText(str(len(servers)))
        self.metrics["favorites"].setText(str(sum(s.favorite for s in servers)))
        self.metrics["sessions"].setText(str(len(self.app.alive_sessions())))
        self.metrics["vault"].setText("Unlocked" if ctx.vault.is_unlocked else "Locked")
        by_alias = {s.alias.lower(): s for s in servers}
        recent = sorted([s for s in servers if s.last_connected], key=lambda s: s.last_connected, reverse=True)[:8]
        for lw, items, empty in ((self.recent, recent, "Servers you connect to appear here."),
                                 (self.favs, [s for s in servers if s.favorite], "Star a server to pin it here.")):
            lw.clear()
            for s in items:
                sub = _ago(s.last_connected) if lw is self.recent else s.target
                it = QListWidgetItem(THEME.icon("star_fill" if s.favorite else "terminal",
                                                s.color or (THEME.c("accent") if s.favorite else None)),
                                     f"{s.name}   —   {sub}")
                it.setData(Qt.ItemDataRole.UserRole, s.id)
                it.setToolTip(f"Connect to {s.target} (Enter or double-click)")
                lw.addItem(it)
            if not items:
                it = QListWidgetItem(empty)
                it.setFlags(Qt.ItemFlag.NoItemFlags)
                lw.addItem(it)
        del by_alias

    def check(self):
        self.hc_btn.setEnabled(False)
        self.hc_text.setText("Checking…")
        self.app.run_health_checks(self._checked)

    def _checked(self, res: dict):
        self.hc_btn.setEnabled(True)
        up = sum(1 for ok, *_ in res.values() if ok)
        down = [a for a, (ok, *_) in res.items() if not ok]
        self.hc_text.setText(f"{up} of {len(res)} reachable" + (f". Not answering: {', '.join(down[:12])}" if down else ".")
                             + f"  (checked {datetime.now():%H:%M})")


# ==================================================================== Servers
class ServersPage(QWidget):
    def __init__(self, app, favorites_only: bool = False):
        super().__init__()
        self.app = app
        self.fav_only = favorites_only
        self.health: dict[str, tuple] = {}
        lay = page_layout(self)
        self.title = "Favorites" if favorites_only else "Servers"
        right = [button("Import…", "import", slot=lambda: app.import_wizard()),
                 button("Add server", "add", "primary", slot=app.add_server)]
        lay.addWidget(page_header(self.title, "Starred servers for quick access." if favorites_only else
                                  "Double-click to connect. Right-click for more actions.", right))
        bar = QHBoxLayout()
        self.search = SearchField("Search name, command, host, tag")
        self.search.textChanged.connect(self.refresh)
        self.env = QComboBox()
        self.env.setAccessibleName("Environment filter")
        self.env.currentIndexChanged.connect(self.refresh)
        self.tag = QComboBox()
        self.tag.setAccessibleName("Tag filter")
        self.tag.currentIndexChanged.connect(self.refresh)
        self.sort = QComboBox()
        self.sort.addItems(["Sort: Name", "Sort: Recently used", "Sort: Host", "Sort: Most used"])
        self.sort.currentIndexChanged.connect(self.refresh)
        self.view_list = tool("list", "Grouped list", lambda: self.set_view("list"), checkable=True)
        self.view_table = tool("table", "Compact table", lambda: self.set_view("table"), checkable=True)
        bar.addWidget(self.search, 2)
        bar.addWidget(self.env)
        bar.addWidget(self.tag)
        bar.addWidget(self.sort)
        bar.addWidget(self.view_list)
        bar.addWidget(self.view_table)
        lay.addLayout(bar)
        self.stack = QStackedWidget()
        self.tree = QTreeWidget()
        self.tree.setColumnCount(6)
        self.tree.setHeaderLabels(["Name", "Command", "Address", "Environment", "Sign-in", "Last used"])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c in range(1, 6):
            self.tree.header().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.context_menu)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self._activate(it))
        self.tree.itemSelectionChanged.connect(self._sel_changed)
        self.tree.setAccessibleName(self.title)
        self.empty = EmptyState("servers", "No servers yet" if not favorites_only else "No favorites yet",
                                "Add your first server, or import an existing list (CSV, TXT, ~/.ssh/config, backup)."
                                if not favorites_only else "Right-click a server and choose Add to Favorites.",
                                "Add server" if not favorites_only else None, app.add_server)
        self.stack.addWidget(self.tree)
        self.stack.addWidget(self.empty)
        lay.addWidget(self.stack, 1)
        foot = QHBoxLayout()
        self.sel_label = label("", "muted")
        self.bulk_edit = button("Edit selected…", "edit", slot=self.edit_selected)
        self.bulk_del = button("Delete selected", "delete", "danger", slot=self.delete_selected)
        foot.addWidget(self.sel_label, 1)
        foot.addWidget(self.bulk_edit)
        foot.addWidget(self.bulk_del)
        lay.addLayout(foot)
        self.set_view(app.ctx.settings.server_view, save=False)

    def set_view(self, v: str, save: bool = True):
        self.view = v
        self.view_list.setChecked(v == "list")
        self.view_table.setChecked(v == "table")
        self.tree.setSortingEnabled(v == "table")
        if save and self.app.ctx.settings.server_view != v:
            self.app.ctx.settings.server_view = v
            self.app.ctx.save_settings()
        self.refresh()

    def _filters(self, servers):
        envs = sorted({s.environment for s in servers if s.environment}, key=str.lower)
        tags = sorted({t for s in servers for t in s.tags}, key=str.lower)
        for combo, items, first in ((self.env, envs, "All environments"), (self.tag, tags, "All tags")):
            cur = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(first, None)
            for x in items:
                combo.addItem(x, x)
            combo.setCurrentIndex(max(0, combo.findData(cur)))
            combo.blockSignals(False)

    def refresh(self):
        all_servers = self.app.ctx.vault.list_servers()
        if self.fav_only:
            all_servers = [s for s in all_servers if s.favorite]
        self._filters(all_servers)
        q, env, tag = self.search.text(), self.env.currentData(), self.tag.currentData()
        servers = [s for s in all_servers if s.matches(q) and (env is None or s.environment == env)
                   and (tag is None or tag in s.tags)]
        key = [lambda s: s.name.lower(), lambda s: s.last_connected or "", lambda s: s.host,
               lambda s: s.connect_count][self.sort.currentIndex()]
        servers.sort(key=key, reverse=self.sort.currentIndex() in (1, 3))
        selected = {it.data(0, Qt.ItemDataRole.UserRole) for it in self.tree.selectedItems()}
        self.tree.clear()
        self.stack.setCurrentIndex(0 if all_servers else 1)
        if self.view == "list":
            groups: dict[str, list[Server]] = {}
            for s in servers:
                groups.setdefault(s.environment or "No environment", []).append(s)
            order = sorted(groups, key=lambda g: (g == "No environment", g.lower()))
            single = len(order) <= 1
            for g in order:
                parent = None
                if not single:
                    parent = QTreeWidgetItem(self.tree, [f"{g}  ·  {len(groups[g])}"])
                    parent.setFlags(Qt.ItemFlag.ItemIsEnabled)
                    f = parent.font(0)
                    f.setBold(True)
                    parent.setFont(0, f)
                    parent.setForeground(0, QColor(THEME.c("muted")))
                    parent.setFirstColumnSpanned(True)
                for s in groups[g]:
                    self._add_item(parent, s, selected)
                if parent:
                    parent.setExpanded(True)
            self.tree.setRootIsDecorated(False)
        else:
            for s in servers:
                self._add_item(None, s, selected)
        self._sel_changed()

    def _add_item(self, parent, s: Server, selected):
        h = self.health.get(s.alias)
        status = "" if not h else (f"● up {h[1]:.0f} ms" if h[0] else "● down")
        it = QTreeWidgetItem([s.name, s.alias, s.target, s.environment or "—", AUTH_LABELS.get(s.auth_type, ""),
                              _ago(s.last_connected) + (f"   {status}" if status else "")])
        if parent is None:
            self.tree.addTopLevelItem(it)
        else:
            parent.addChild(it)
        it.setData(0, Qt.ItemDataRole.UserRole, s.id)
        it.setIcon(0, THEME.icon("star_fill" if s.favorite else "pc", s.color or (THEME.c("accent") if s.favorite else THEME.c("muted"))))
        tip = s.description or s.target
        if s.tags:
            tip += "\nTags: " + ", ".join(s.tags)
        it.setToolTip(0, tip)
        if s.is_production:
            it.setForeground(3, QColor(THEME.c("danger")))
        if h:
            it.setForeground(5, QColor(THEME.c("success" if h[0] else "danger")))
        if s.id in selected:
            it.setSelected(True)

    def selected_servers(self) -> list[Server]:
        out = []
        for it in self.tree.selectedItems():
            sid = it.data(0, Qt.ItemDataRole.UserRole)
            if sid:
                s = self.app.ctx.vault.get_by_id(sid)
                if s:
                    out.append(s)
        return out

    def _sel_changed(self):
        n = len(self.selected_servers())
        self.sel_label.setText(f"{n} selected" if n > 1 else "")
        self.bulk_edit.setVisible(n > 1)
        self.bulk_del.setVisible(n > 1)

    def _activate(self, it):
        sid = it.data(0, Qt.ItemDataRole.UserRole)
        if sid:
            self.app.connect_server(self.app.ctx.vault.get_by_id(sid))

    def context_menu(self, pos):
        servers = self.selected_servers()
        if not servers:
            return
        s = servers[0]
        m = QMenu(self)
        if len(servers) == 1:
            m.addAction(THEME.icon("play"), "Connect", lambda: self.app.connect_server(s, external=False))
            m.addAction(THEME.icon("external"), "Connect in external terminal", lambda: self.app.connect_server(s, external=True))
            m.addAction(THEME.icon("folder"), "Browse files (SFTP)", lambda: self.app.open_sftp(s))
            m.addAction(THEME.icon("check"), "Test connection", lambda: self.app.test_connection(s))
            m.addSeparator()
            m.addAction(THEME.icon("edit"), "Edit…", lambda: self.app.edit_server(s))
            m.addAction(THEME.icon("duplicate"), "Duplicate", lambda: self.app.duplicate_server(s))
            m.addAction(THEME.icon("star" if s.favorite else "star_fill"),
                        "Remove from Favorites" if s.favorite else "Add to Favorites", lambda: self.app.toggle_favorite(s))
            m.addSeparator()
            if s.auth_type == AUTH_PASSWORD:
                m.addAction(THEME.icon("key"), "Copy password", lambda: self.app.copy_password(s))
            m.addAction(THEME.icon("copy"), "Copy address", lambda: self.app.copy_text(s.target, "Address copied"))
            m.addAction(THEME.icon("terminal"), f"Copy command ({s.alias})", lambda: self.app.copy_text(s.alias, "Command copied"))
            m.addSeparator()
        else:
            m.addAction(THEME.icon("edit"), f"Edit {len(servers)} servers…", self.edit_selected)
            m.addAction(THEME.icon("star_fill"), "Add to Favorites", lambda: [self.app.toggle_favorite(x, True) for x in servers])
        m.addAction(THEME.icon("delete", THEME.c("danger")), "Delete…" if len(servers) == 1 else f"Delete {len(servers)} servers…",
                    self.delete_selected)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def edit_selected(self):
        servers = self.selected_servers()
        if len(servers) == 1:
            self.app.edit_server(servers[0])
        elif servers:
            self.app.bulk_edit(servers)

    def delete_selected(self):
        self.app.delete_servers(self.selected_servers())

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Delete:
            self.delete_selected()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.selected_servers():
            self.app.connect_server(self.selected_servers()[0])
        else:
            super().keyPressEvent(e)


# =================================================================== Sessions
class TerminalTab(QWidget):
    def __init__(self, app, sess):
        super().__init__()
        self.app, self.sess = app, sess
        s = sess.server
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        bar = QFrame()
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 6, 10, 6)
        self.dot = StatusDot("busy")
        self.status = label("Connecting…", "muted")
        bl.addWidget(self.dot)
        bl.addWidget(label(f"<b>{s.name}</b>  <span style='color:{THEME.c('muted')}'>{s.target}</span>"))
        bl.addWidget(self.status)
        bl.addStretch()
        self.reconnect_btn = button("Reconnect", "refresh", slot=lambda: self.app.sessions.reconnect(self.sess))
        self.reconnect_btn.hide()
        bl.addWidget(self.reconnect_btn)
        bl.addWidget(tool("folder", "Browse files on this server", lambda: self.app.open_sftp(s)))
        bl.addWidget(tool("cancel", "Disconnect this server (closes its sessions and forwards)",
                          lambda: self.app.disconnect_server(s.id)))
        lay.addWidget(bar)
        if s.is_production:
            ban = QFrame()
            ban.setProperty("role", "banner-prod")
            bnl = QHBoxLayout(ban)
            bnl.setContentsMargins(12, 4, 12, 4)
            bnl.addWidget(label(f"PRODUCTION — {s.name}. Commands here affect a live system."))
            lay.addWidget(ban)
        size = app.ctx.effective(s)["font_size"]
        g = app.ctx.settings
        from .terminal import TerminalWidget     # pyte loads only once a terminal is opened
        self.term = TerminalWidget(g.terminal_font, size, g.terminal_theme, g.scrollback)
        lay.addWidget(self.term, 1)
        self.term.send.connect(sess.write)
        self.term.resized.connect(sess.resize)
        sess.data.connect(self.term.feed)
        sess.opened.connect(self._opened)
        sess.ended.connect(self._ended)
        sess.failed.connect(self._failed)
        sess.size = self.term.size_cells()

    def _opened(self):
        self.dot.set_state("up", "Connected")
        self.status.setText("Connected")
        self.reconnect_btn.hide()
        self.term.read_only = False
        self.sess.resize(*self.term.size_cells())
        self.term.setFocus()

    def _ended(self, reason: str):
        self.dot.set_state("down", reason)
        self.status.setText(reason)
        self.reconnect_btn.show()
        self.term.read_only = True
        self.term.feed(f"\r\n\x1b[2m[{reason}]\x1b[0m\r\n".encode())

    def _failed(self, msg: str):
        self.dot.set_state("down", msg)
        self.status.setText("Not connected")
        self.reconnect_btn.show()
        self.term.read_only = True
        self.term.feed(f"\x1b[31m{msg}\x1b[0m\r\n".encode())

    def apply_settings(self):
        g = self.app.ctx.settings
        self.term.set_theme(g.terminal_theme)
        self.term.set_font(g.terminal_font, self.app.ctx.effective(self.sess.server)["font_size"])


class SessionsPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        split = QSplitter()
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(16, 18, 8, 12)
        sl.addWidget(label("Connections", "section"))
        self.conn_list = QTreeWidget()
        self.conn_list.setHeaderLabels(["Server", "State", "Time"])
        self.conn_list.setRootIsDecorated(False)
        self.conn_list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.conn_list.itemDoubleClicked.connect(lambda it, c: self._switch(it))
        sl.addWidget(self.conn_list, 1)
        r = QHBoxLayout()
        r.addWidget(button("Switch to", slot=lambda: self._switch(self.conn_list.currentItem())))
        r.addWidget(button("Reconnect", slot=self._reconnect_sel))
        r.addWidget(button("Disconnect", kind="danger", slot=self._disconnect_sel))
        sl.addLayout(r)
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.empty = EmptyState("terminal", "No active sessions", "Connect to a server to open a terminal here. "
                                "Use Quick Connect or double-click a server.")
        self.right = QStackedWidget()
        self.right.addWidget(self.empty)
        self.right.addWidget(self.tabs)
        split.addWidget(side)
        split.addWidget(self.right)
        split.setSizes([260, 900])
        split.setCollapsible(1, False)
        lay.addWidget(split)
        self._timer = QTimer(self, interval=1000, timeout=self.refresh_list)   # runs only while visible

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh_list()
        self._timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()

    def busy(self) -> bool:
        return self.tabs.count() > 0

    def add_session(self, sess):
        tab = TerminalTab(self.app, sess)
        i = self.tabs.addTab(tab, THEME.icon("terminal"), sess.server.name)
        self.tabs.setTabToolTip(i, sess.server.target)
        tab.term.title_changed.connect(lambda t, tab=tab: self._title(tab, t))
        self.tabs.setCurrentIndex(i)
        self.right.setCurrentIndex(1)
        tab.term.setFocus()
        self.refresh_list()

    def _title(self, tab, t):
        i = self.tabs.indexOf(tab)
        if i >= 0:
            self.tabs.setTabToolTip(i, t)

    def close_tab(self, i: int):
        tab = self.tabs.widget(i)
        if tab.sess.alive and self.app.ctx.settings.confirm_disconnect:
            if QMessageBox.question(self, "Close session", f"Close the session on {tab.sess.server.name}?") \
                    != QMessageBox.StandardButton.Yes:
                return
        self.tabs.removeTab(i)
        self.app.sessions.close_session(tab.sess)
        tab.deleteLater()
        if not self.tabs.count():
            self.right.setCurrentIndex(0)
        self.refresh_list()

    def close_current(self):
        if self.tabs.count():
            self.close_tab(self.tabs.currentIndex())

    def cycle(self, step: int):
        if self.tabs.count():
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % self.tabs.count())
            self.tabs.currentWidget().term.setFocus()

    def focus_server(self, sid: int) -> bool:
        for i in range(self.tabs.count()):
            if self.tabs.widget(i).sess.server.id == sid:
                self.tabs.setCurrentIndex(i)
                self.tabs.widget(i).term.setFocus()
                return True
        return False

    def tabs_for(self, sid: int):
        return [self.tabs.widget(i) for i in range(self.tabs.count()) if self.tabs.widget(i).sess.server.id == sid]

    def refresh_list(self):
        if not self.isVisible() and self.conn_list.topLevelItemCount():
            return
        cur = self.conn_list.currentItem().data(0, Qt.ItemDataRole.UserRole) if self.conn_list.currentItem() else None
        self.conn_list.clear()
        for c in self.app.connections():
            if c.state == "disconnected" and not self.tabs_for(c.server.id):
                continue
            n = len([s for s in self.app.alive_sessions() if s.conn is c])
            fw = len(c.tunnels)
            state = {"connected": "Connected", "connecting": "Connecting…", "failed": "Failed",
                     "disconnected": "Disconnected"}[c.state]
            extra = []
            if n:
                extra.append(f"{n} tab{'s' * (n != 1)}")
            if fw:
                extra.append(f"{fw} forward{'s' * (fw != 1)}")
            elapsed = _duration(time.time() - c.started) if c.state == "connected" else ""
            if c.deadline is not None:
                elapsed = _duration(max(0, c.deadline - time.monotonic())) + " left"
            it = QTreeWidgetItem([c.server.name, state + (f" · {', '.join(extra)}" if extra else ""), elapsed])
            it.setData(0, Qt.ItemDataRole.UserRole, c.server.id)
            it.setForeground(1, QColor(THEME.c({"connected": "success", "failed": "danger"}.get(c.state, "muted"))))
            if c.error and c.state == "failed":
                it.setToolTip(1, c.error)
            self.conn_list.addTopLevelItem(it)
            if c.server.id == cur:
                self.conn_list.setCurrentItem(it)

    def _sel_id(self):
        it = self.conn_list.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it else None

    def _switch(self, it):
        if it and not self.focus_server(it.data(0, Qt.ItemDataRole.UserRole)):
            self.app.connect_server(self.app.ctx.vault.get_by_id(it.data(0, Qt.ItemDataRole.UserRole)), external=False)

    def _reconnect_sel(self):
        sid = self._sel_id()
        if sid is None:
            return
        tabs = self.tabs_for(sid)
        if tabs:
            for t in tabs:
                self.app.sessions.reconnect(t.sess)
        else:
            self.app.connect_server(self.app.ctx.vault.get_by_id(sid), external=False)

    def _disconnect_sel(self):
        sid = self._sel_id()
        if sid is not None:
            self.app.disconnect_server(sid)


# ============================================================ Port forwarding
class TunnelsPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = page_layout(self)
        lay.addWidget(page_header("Port forwarding", "Named tunnels through your servers. Local forwards listen on "
                                  "127.0.0.1 unless you choose another address.",
                                  [button("Add forward", "add", "primary", slot=self.add)]))
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Name", "Server", "Type", "Listen", "Forward to", "Auto", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.cellDoubleClicked.connect(lambda r, c: self.toggle())
        self.empty = EmptyState("tunnel", "No port forwards", "Add a forward to reach a database or web app on a "
                                "server as if it ran on this PC.", "Add forward", self.add)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.table)
        self.stack.addWidget(self.empty)
        lay.addWidget(self.stack, 1)
        r = QHBoxLayout()
        self.start_btn = button("Start", "play", slot=self.toggle)
        r.addWidget(self.start_btn)
        r.addWidget(button("Edit…", "edit", slot=self.edit))
        r.addWidget(button("Delete", "delete", "danger", slot=self.delete))
        r.addStretch()
        lay.addLayout(r)
        self.table.itemSelectionChanged.connect(self._sel)
        self.tunnels: list[Tunnel] = []

    def refresh(self):
        v = self.app.ctx.vault
        names = {s.id: s.name for s in v.list_servers()}
        self.tunnels = v.list_tunnels()
        self.stack.setCurrentIndex(0 if self.tunnels else 1)
        sel = self.table.currentRow()
        self.table.setRowCount(len(self.tunnels))
        for i, t in enumerate(self.tunnels):
            st = self.app.tunnel_state(t)
            vals = [t.name, names.get(t.server_id, "?"), TUNNEL_KINDS[t.kind], f"{t.bind_host}:{t.bind_port}",
                    "—" if t.kind == "D" else f"{t.dest_host}:{t.dest_port}", "Yes" if t.auto_start else "No",
                    {"running": "● Running", "starting": "Starting…", "stopped": "Stopped"}[st]]
            for j, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if j == 3 and t.exposes_network:
                    it.setForeground(QColor(THEME.c("warning")))
                    it.setToolTip("Listening on a network address: other devices can use this forward.")
                if j == 6:
                    it.setForeground(QColor(THEME.c("success" if st == "running" else "muted")))
                self.table.setItem(i, j, it)
        if 0 <= sel < len(self.tunnels):
            self.table.selectRow(sel)
        self._sel()

    def _cur(self) -> Tunnel | None:
        r = self.table.currentRow()
        return self.tunnels[r] if 0 <= r < len(self.tunnels) else None

    def _sel(self):
        t = self._cur()
        running = t is not None and self.app.tunnel_state(t) == "running"
        self.start_btn.setText("Stop" if running else "Start")
        self.start_btn.setIcon(THEME.icon("stop" if running else "play"))
        self.start_btn.setEnabled(t is not None)

    def toggle(self):
        t = self._cur()
        if not t:
            return
        if self.app.tunnel_state(t) == "running":
            self.app.sessions.stop_tunnel(t)
        else:
            from ..ssh.tunnels import port_available
            from .server_editor import confirm_exposed
            if t.exposes_network and not confirm_exposed(self, t):
                return
            if t.kind in ("L", "D") and not port_available(t.bind_host, t.bind_port):
                self.app.toast(f"Port {t.bind_port} on {t.bind_host} is already in use on this PC.", "error")
                return
            self.app.sessions.start_tunnel(t)
        QTimer.singleShot(300, self.refresh)

    def add(self):
        servers = self.app.ctx.vault.list_servers()
        if not servers:
            self.app.toast("Add a server first.", "warning")
            return
        names = [f"{s.name} ({s.alias})" for s in servers]
        choice, ok = QInputDialog.getItem(self, "Add forward", "Through which server?", names, 0, False)
        if not ok:
            return
        from .server_editor import TunnelEditor
        d = TunnelEditor(self, Tunnel(server_id=servers[names.index(choice)].id))
        if d.exec():
            self.app.ctx.vault.save_tunnel(d.result_tunnel)
            self.refresh()

    def edit(self):
        t = self._cur()
        if not t:
            return
        from .server_editor import TunnelEditor
        d = TunnelEditor(self, t)
        if d.exec():
            if self.app.tunnel_state(t) == "running":
                self.app.sessions.stop_tunnel(t)
            self.app.ctx.vault.save_tunnel(d.result_tunnel)
            self.refresh()

    def delete(self):
        t = self._cur()
        if t and QMessageBox.question(self, "Delete forward", f"Delete '{t.name}'?") == QMessageBox.StandardButton.Yes:
            if self.app.tunnel_state(t) == "running":
                self.app.sessions.stop_tunnel(t)
            self.app.ctx.vault.delete_tunnel(t.id)
            self.refresh()


# ============================================================ File transfers
REMOTE_MIME = "application/x-sshvault-remote-paths"


class _Job(QObject):
    progress = Signal(int, int)
    finished = Signal(str)      # "" = ok, else error


class RemoteTable(QTableWidget):
    dropped_urls = Signal(list)

    def __init__(self):
        super().__init__(0, 4)
        self.setHorizontalHeaderLabels(["Name", "Size", "Modified", "Permissions"])
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.verticalHeader().hide()
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.cwd = "/"

    def startDrag(self, actions):
        names = [self.item(r.row(), 0).data(Qt.ItemDataRole.UserRole) for r in self.selectionModel().selectedRows()]
        names = [n for n in names if n and n != ".."]
        if not names:
            return
        md = QMimeData()
        md.setData(REMOTE_MIME, "\n".join(str(PurePosixPath(self.cwd) / n) for n in names).encode())
        d = QDrag(self)
        d.setMimeData(md)
        d.exec(Qt.DropAction.CopyAction)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        self.dropped_urls.emit([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
        e.acceptProposedAction()


class LocalTree(QTreeView):
    dropped_remote = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(REMOTE_MIME):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(REMOTE_MIME):
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasFormat(REMOTE_MIME):
            self.dropped_remote.emit(bytes(e.mimeData().data(REMOTE_MIME)).decode().split("\n"))
            e.acceptProposedAction()


class TransfersPage(QWidget):
    listed = Signal(object, str)          # (entries | exception, path)

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.conn = None
        self.pending_sid = None
        self.sftp: paramiko.SFTPClient | None = None
        self.sftp_lock = threading.Lock()
        self.jobs: list[dict] = []
        lay = page_layout(self)
        top = QHBoxLayout()
        self.server = QComboBox()
        self.server.setMinimumWidth(260)
        self.server.setAccessibleName("Server")
        self.connect_btn = button("Connect", "plug", "primary", slot=self.connect_selected)
        self.state = label("Not connected", "muted")
        top.addWidget(self.server)
        top.addWidget(self.connect_btn)
        top.addWidget(self.state, 1)
        lay.addWidget(page_header("File transfers", "Drag files between the panes, or from Explorer onto the server."))
        lay.addLayout(top)
        split = QSplitter()
        # local pane
        lw = QWidget(); ll = QVBoxLayout(lw); ll.setContentsMargins(0, 0, 0, 0)
        lr = QHBoxLayout()
        lr.addWidget(label("This PC", "section"))
        self.local_path = QLineEdit(str(Path.home()))
        self.local_path.returnPressed.connect(lambda: self.set_local(self.local_path.text()))
        lr.addWidget(self.local_path, 1)
        lr.addWidget(tool("up", "Up one folder", lambda: self.set_local(str(Path(self.local_path.text()).parent))))
        ll.addLayout(lr)
        self.fs = QFileSystemModel()
        self.fs.setRootPath("")
        self.fs.setFilter(QDir.Filter.AllEntries | QDir.Filter.NoDotAndDotDot | QDir.Filter.AllDirs)
        self.local = LocalTree()
        self.local.setModel(self.fs)
        self.local.setColumnWidth(0, 260)
        self.local.doubleClicked.connect(self._local_open)
        self.local.dropped_remote.connect(self.download_paths)
        ll.addWidget(self.local, 1)
        lb = QHBoxLayout()
        lb.addWidget(button("Upload →", "upload", slot=self.upload_selected))
        lb.addStretch()
        ll.addLayout(lb)
        # remote pane
        rw = QWidget(); rl = QVBoxLayout(rw); rl.setContentsMargins(0, 0, 0, 0)
        rr = QHBoxLayout()
        rr.addWidget(label("Server", "section"))
        self.remote_path = QLineEdit("/")
        self.remote_path.returnPressed.connect(lambda: self.list_remote(self.remote_path.text()))
        rr.addWidget(self.remote_path, 1)
        rr.addWidget(tool("up", "Up one folder", lambda: self.list_remote(str(PurePosixPath(self.remote.cwd).parent))))
        rr.addWidget(tool("refresh", "Refresh", lambda: self.list_remote(self.remote.cwd)))
        rr.addWidget(tool("new_folder", "New folder", self.mkdir))
        rl.addLayout(rr)
        self.remote = RemoteTable()
        self.remote.cellDoubleClicked.connect(self._remote_open)
        self.remote.dropped_urls.connect(self.upload_paths)
        self.remote.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.remote.customContextMenuRequested.connect(self._remote_menu)
        rl.addWidget(self.remote, 1)
        rb = QHBoxLayout()
        rb.addWidget(button("← Download", "download", slot=self.download_selected))
        rb.addWidget(button("Rename…", "rename", slot=self.rename))
        rb.addWidget(button("Permissions…", "key", slot=self.chmod))
        rb.addWidget(button("Delete…", "delete", "danger", slot=self.delete_remote))
        rb.addStretch()
        rl.addLayout(rb)
        split.addWidget(lw)
        split.addWidget(rw)
        lay.addWidget(split, 3)
        lay.addWidget(label("Transfers", "section"))
        self.queue = QTableWidget(0, 4)
        self.queue.setHorizontalHeaderLabels(["File", "Direction", "Progress", ""])
        self.queue.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.queue.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.queue.verticalHeader().hide()
        self.queue.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.queue.setMaximumHeight(170)
        lay.addWidget(self.queue, 1)
        self.listed.connect(self._fill_remote)
        self.set_local(str(Path.home()))
        self._remote_enabled(False)

    # ------------------------------------------------------------- server
    def refresh(self):
        cur = self.server.currentData()
        self.server.blockSignals(True)
        self.server.clear()
        for s in self.app.ctx.vault.list_servers():
            self.server.addItem(THEME.icon("pc"), f"{s.name}  ({s.target})", s.id)
        if cur is not None:
            self.server.setCurrentIndex(max(0, self.server.findData(cur)))
        self.server.blockSignals(False)

    def open_for(self, server: Server):
        self.refresh()
        self.server.setCurrentIndex(max(0, self.server.findData(server.id)))
        self.connect_selected()

    def connect_selected(self):
        sid = self.server.currentData()
        if sid is None:
            return
        s = self.app.ctx.vault.get_by_id(sid)
        self.close_sftp()
        self.pending_sid = sid
        self.state.setText(f"Connecting to {s.name}…")
        self.connect_btn.setEnabled(False)

        def ready(conn):
            transport = conn.transport
            try:
                import paramiko
                sftp = paramiko.SFTPClient.from_transport(transport)
                home = sftp.normalize(".")
            except Exception as e:  # noqa: BLE001
                self.listed.emit(e, "")
                return
            with conn._lock:
                if self.pending_sid != sid or transport is not conn.transport or not conn.active:
                    sftp.close()
                    return
                conn.sftp_users = getattr(conn, "sftp_users", 0) + 1
                self.conn, self.sftp = conn, sftp
                self.pending_sid = None
            self._list_worker(home)

        c = self.app.sessions.ensure_connected(s, then=ready, on_fail=lambda e: self.listed.emit(RuntimeError(e), ""))
        if c is None:
            self.connect_btn.setEnabled(True)
            self.state.setText("Not connected")

    def busy(self) -> bool:
        return self.sftp is not None or any(not j.get("done") for j in self.jobs)

    def release(self):
        self.close_sftp()

    def close_sftp(self):
        self.pending_sid = None
        if self.sftp:
            try:
                self.sftp.close()
            except Exception:
                pass
            if self.conn:
                self.conn.sftp_users = max(0, getattr(self.conn, "sftp_users", 1) - 1)
        self.sftp = self.conn = None
        self._remote_enabled(False)

    def _remote_enabled(self, on: bool):
        self.remote.setEnabled(on)
        self.remote_path.setEnabled(on)

    # ------------------------------------------------------------- remote
    def list_remote(self, path: str):
        if self.sftp:
            threading.Thread(target=self._list_worker, args=(path,), daemon=True).start()

    def _list_worker(self, path: str):
        try:
            with self.sftp_lock:
                path = self.sftp.normalize(path)
                entries = self.sftp.listdir_attr(path)
            self.listed.emit(entries, path)
        except Exception as e:  # noqa: BLE001
            self.listed.emit(e, path)

    def _fill_remote(self, entries, path: str):
        self.connect_btn.setEnabled(True)
        if isinstance(entries, Exception):
            msg = str(entries) or entries.__class__.__name__
            if not self.sftp:
                self.state.setText("Not connected")
            self.app.toast(f"Files: {msg}", "error")
            return
        if not self.sftp or not self.conn or not self.conn.active:
            return
        self._remote_enabled(True)
        self.state.setText(f"Connected to {self.conn.server.name}")
        self.remote.cwd = path
        self.remote_path.setText(path)
        entries = sorted(entries, key=lambda a: (not stat.S_ISDIR(a.st_mode or 0), a.filename.lower()))
        rows = ([None] if path != "/" else []) + entries
        self.remote.setRowCount(len(rows))
        for i, a in enumerate(rows):
            if a is None:
                vals, is_dir, name = ["..", "", "", ""], True, ".."
            else:
                is_dir = stat.S_ISDIR(a.st_mode or 0)
                name = a.filename
                vals = [name, "" if is_dir else file_size(a.st_size or 0),
                        datetime.fromtimestamp(a.st_mtime).strftime("%Y-%m-%d %H:%M") if a.st_mtime else "",
                        stat.filemode(a.st_mode or 0)]
            for j, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if j == 0:
                    it.setIcon(THEME.icon("folder" if is_dir else "copy", THEME.c("accent") if is_dir else THEME.c("muted")))
                    it.setData(Qt.ItemDataRole.UserRole, name)
                    it.setData(Qt.ItemDataRole.UserRole + 1, is_dir)
                self.remote.setItem(i, j, it)

    def _remote_open(self, row, col):
        it = self.remote.item(row, 0)
        if it and it.data(Qt.ItemDataRole.UserRole + 1):
            self.list_remote(str(PurePosixPath(self.remote.cwd) / it.data(Qt.ItemDataRole.UserRole)))

    def _remote_selected(self) -> list[tuple[str, bool]]:
        out = []
        for r in self.remote.selectionModel().selectedRows():
            it = self.remote.item(r.row(), 0)
            if it and it.data(Qt.ItemDataRole.UserRole) != "..":
                out.append((str(PurePosixPath(self.remote.cwd) / it.data(Qt.ItemDataRole.UserRole)),
                            bool(it.data(Qt.ItemDataRole.UserRole + 1))))
        return out

    def _remote_menu(self, pos):
        m = QMenu(self)
        m.addAction(THEME.icon("download"), "Download", self.download_selected)
        m.addAction(THEME.icon("rename"), "Rename…", self.rename)
        m.addAction(THEME.icon("key"), "Permissions…", self.chmod)
        m.addAction(THEME.icon("new_folder"), "New folder…", self.mkdir)
        m.addSeparator()
        m.addAction(THEME.icon("delete", THEME.c("danger")), "Delete…", self.delete_remote)
        m.exec(self.remote.viewport().mapToGlobal(pos))

    def _remote_op(self, fn, done_msg: str):
        def work():
            try:
                with self.sftp_lock:
                    fn(self.sftp)
                    entries = self.sftp.listdir_attr(self.remote.cwd)
                self.listed.emit(entries, self.remote.cwd)
            except Exception as e:  # noqa: BLE001
                self.listed.emit(e, self.remote.cwd)
        if self.sftp:
            threading.Thread(target=work, daemon=True).start()

    def mkdir(self):
        name, ok = QInputDialog.getText(self, "New folder", "Folder name:")
        if ok and name.strip():
            self._remote_op(lambda s: s.mkdir(str(PurePosixPath(self.remote.cwd) / name.strip())), "")

    def rename(self):
        sel = self._remote_selected()
        if len(sel) != 1:
            return
        old = sel[0][0]
        name, ok = QInputDialog.getText(self, "Rename", "New name:", text=PurePosixPath(old).name)
        if ok and name.strip() and name != PurePosixPath(old).name:
            self._remote_op(lambda s: s.rename(old, str(PurePosixPath(old).parent / name.strip())), "")

    def chmod(self):
        sel = self._remote_selected()
        if not sel:
            return
        mode, ok = QInputDialog.getText(self, "Permissions", "Octal mode (e.g. 644 or 755):", text="644")
        if not ok:
            return
        try:
            m = int(mode.strip(), 8)
            if not 0 <= m <= 0o7777:                  # explicit check: asserts vanish under python -O
                raise ValueError(mode)
        except ValueError:
            self.app.toast("Use an octal mode like 644 or 755.", "error")
            return
        self._remote_op(lambda s: [s.chmod(p, m) for p, _ in sel], "")

    def delete_remote(self):
        sel = self._remote_selected()
        if not sel:
            return
        names = "\n".join(p for p, _ in sel[:10]) + ("\n…" if len(sel) > 10 else "")
        if QMessageBox.question(self, "Delete on server", f"Permanently delete these from the server?\n\n{names}\n\n"
                                "Folders are deleted with everything inside. This cannot be undone.") \
                != QMessageBox.StandardButton.Yes:
            return

        def rm(s, p, is_dir):
            if is_dir:
                for a in s.listdir_attr(p):
                    rm(s, f"{p}/{a.filename}", stat.S_ISDIR(a.st_mode or 0))
                s.rmdir(p)
            else:
                s.remove(p)
        self._remote_op(lambda s: [rm(s, p, d) for p, d in sel], "")

    # ---------------------------------------------------------- local pane
    def set_local(self, path: str):
        p = Path(path)
        if p.is_dir():
            self.local.setRootIndex(self.fs.index(str(p)))
            self.local_path.setText(str(p))

    def _local_open(self, idx: QModelIndex):
        p = Path(self.fs.filePath(idx))
        if p.is_dir():
            self.set_local(str(p))

    # ------------------------------------------------------------ transfers
    def upload_selected(self):
        paths = list({self.fs.filePath(i) for i in self.local.selectionModel().selectedRows()})
        self.upload_paths(paths)

    def upload_paths(self, paths: list[str]):
        if not self.sftp:
            self.app.toast("Connect to a server first.", "warning")
            return
        for p in paths:
            self._start_transfer("up", Path(p), str(PurePosixPath(self.remote.cwd) / Path(p).name))

    def download_selected(self):
        for p, is_dir in self._remote_selected():
            self._start_transfer("down", Path(self.local_path.text()) / PurePosixPath(p).name, p, is_dir)

    def download_paths(self, paths: list[str]):
        target = Path(self.local_path.text())
        for p in paths:
            if p:
                name = safe_local_name(PurePosixPath(p).name)
                if name is None or not _inside(target, target / name):
                    self.app.toast(f"Not downloaded: '{PurePosixPath(p).name}' is not a safe file name on Windows.",
                                   "error")
                    continue
                dest = target / name
                if dest.exists() and QMessageBox.question(
                        self, "Replace?", f"'{name}' already exists in {target}.\n\nReplace it"
                        f"{' (files with the same names inside are overwritten)' if dest.is_dir() else ''}?") \
                        != QMessageBox.StandardButton.Yes:
                    continue
                # file or folder is decided in the transfer thread: no network I/O on the UI thread, and the shared
                # listing client (self.sftp) is never used from two threads at once
                self._start_transfer("down", dest, p, None)

    def _start_transfer(self, direction: str, local: Path, remote: str, remote_is_dir: bool | None = False):
        row = self.queue.rowCount()
        self.queue.insertRow(row)
        self.queue.setItem(row, 0, QTableWidgetItem(local.name if direction == "up" else PurePosixPath(remote).name))
        self.queue.setItem(row, 1, QTableWidgetItem("Upload" if direction == "up" else "Download"))
        bar = QProgressBar()
        bar.setRange(0, 1000)
        self.queue.setCellWidget(row, 2, bar)
        job = {"cancel": False, "obj": _Job(), "bar": bar}
        cancel = button("Cancel", slot=lambda: job.update(cancel=True))
        cancel.setProperty("kind", "flat")
        self.queue.setCellWidget(row, 3, cancel)
        job["btn"] = cancel
        job["obj"].progress.connect(lambda a, b: bar.setValue(int(1000 * a / b) if b else 1000))
        job["obj"].finished.connect(lambda err: self._job_done(job, row, err))
        self.jobs.append(job)
        t = self.conn.transport
        threading.Thread(target=self._transfer, args=(job, t, direction, local, remote, remote_is_dir), daemon=True).start()

    def _transfer(self, job, transport, direction, local: Path, remote: str, remote_is_dir: bool):
        last = [0.0]

        def cb(done, total):
            if job["cancel"]:
                raise InterruptedError("Cancelled")
            now = time.monotonic()
            if now - last[0] > 0.1 or done == total:
                last[0] = now
                job["obj"].progress.emit(done, total)
        try:
            import paramiko
            sftp = paramiko.SFTPClient.from_transport(transport)
            try:
                if direction == "up":
                    if local.is_dir():
                        self._put_dir(sftp, local, remote, cb)
                    else:
                        sftp.put(str(local), remote, callback=cb)
                else:
                    if remote_is_dir is None:
                        remote_is_dir = stat.S_ISDIR(sftp.stat(remote).st_mode or 0)
                    if remote_is_dir:
                        skipped: list[str] = []
                        self._get_dir(sftp, remote, local, cb, local, skipped)
                        if skipped:
                            raise OSError(f"{len(skipped)} item(s) were not downloaded because their names are not "
                                          f"safe on Windows: {', '.join(skipped[:5])}")
                    else:
                        sftp.get(remote, str(local), callback=cb, max_concurrent_prefetch_requests=PREFETCH)
            finally:
                sftp.close()
            job["obj"].finished.emit("")
        except InterruptedError:
            if direction == "down" and local.is_file():
                local.unlink(missing_ok=True)
            job["obj"].finished.emit("Cancelled")
        except Exception as e:  # noqa: BLE001
            job["obj"].finished.emit(str(e) or e.__class__.__name__)

    def _put_dir(self, sftp, local: Path, remote: str, cb):
        try:
            sftp.mkdir(remote)
        except OSError:
            pass
        for child in local.iterdir():
            r = f"{remote}/{child.name}"
            if child.is_dir():
                self._put_dir(sftp, child, r, cb)
            else:
                sftp.put(str(child), r, callback=cb)

    def _get_dir(self, sftp, remote: str, local: Path, cb, root: Path, skipped: list[str], depth: int = 0):
        if depth > MAX_DOWNLOAD_DEPTH:
            raise OSError(f"Folders are nested more than {MAX_DOWNLOAD_DEPTH} levels deep; download stopped.")
        local.mkdir(parents=True, exist_ok=True)
        for a in sftp.listdir_attr(remote):
            name = safe_local_name(a.filename)
            dest = local / name if name else None
            if dest is None or not _inside(root, dest):
                skipped.append(repr(a.filename))
                continue
            r = f"{remote}/{a.filename}"
            if stat.S_ISDIR(a.st_mode or 0):
                self._get_dir(sftp, r, dest, cb, root, skipped, depth + 1)
            elif stat.S_ISREG(a.st_mode or 0) or not a.st_mode or \
                    (stat.S_ISLNK(a.st_mode) and stat.S_ISREG(sftp.stat(r).st_mode or 0)):
                # links to files are downloaded as plain files; links to folders are not followed (loops)
                sftp.get(r, str(dest), callback=cb, max_concurrent_prefetch_requests=PREFETCH)
            else:      # links to folders, devices, sockets
                skipped.append(repr(a.filename))

    def _job_done(self, job, row, err: str):
        job["done"] = True
        job["btn"].setEnabled(False)
        job["btn"].setText("Done" if not err else ("Cancelled" if err == "Cancelled" else "Failed"))
        if err and err != "Cancelled":
            job["btn"].setToolTip(err)
            self.app.toast(f"Transfer failed: {err}", "error")
        else:
            job["bar"].setValue(1000 if not err else job["bar"].value())
        if not err:
            self.list_remote(self.remote.cwd)


# ================================================================= Activity
class ActivityPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        lay = page_layout(self)
        self.verify_lbl = label("", "muted")
        lay.addWidget(page_header("Activity", "Connections, vault events and changes. Passwords and command output "
                                  "are never recorded.",
                                  [button("Verify integrity", "shield", slot=self.verify),
                                   button("Export redacted…", "export", slot=self.export_redacted)]))
        r = QHBoxLayout()
        self.search = SearchField("Filter activity")
        self.search.textChanged.connect(self.refresh)
        r.addWidget(self.search, 1)
        r.addWidget(self.verify_lbl)
        r.addWidget(button("Full CSV (sensitive)…", "export", slot=self.export))
        lay.addLayout(r)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Time", "Event", "Server", "Details"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        lay.addWidget(self.table, 1)

    def refresh(self):
        rows = self.app.ctx.log.entries(1000, self.search.text().strip())
        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, v in enumerate((r["ts"].replace("T", " "), r["label"], r["alias"], r["detail"])):
                it = QTableWidgetItem(v)
                if r["level"] == "warning":
                    it.setForeground(QColor(THEME.c("warning")))
                self.table.setItem(i, j, it)

    def verify(self):
        ok, n, bad = self.app.ctx.log.verify()
        self.verify_lbl.setProperty("role", "success" if ok else "danger")
        self.verify_lbl.setText(f"All {n} entries verified" if ok else f"Log was modified at entry #{bad}")
        self.verify_lbl.style().polish(self.verify_lbl)

    def export_redacted(self):
        p, _ = QFileDialog.getSaveFileName(self, "Verify and export all activity without aliases or details",
                                           "ssh-vault-events.jsonl", "JSON Lines (*.jsonl)")
        if not p:
            return
        try:
            n = self.app.ctx.log.export_redacted(Path(p))
        except FileExistsError:
            self.app.toast("Choose a new filename. Existing files are preserved.", "warning")
        except (OSError, ValueError, sqlite3.Error) as e:
            self.app.toast(f"Export failed: {e}", "error")
        else:
            self.app.toast(f"Exported {n} verified events without aliases or details.", "success")

    def export(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export activity", str(Path.home() / "ssh-vault-activity.csv"),
                                           "CSV (*.csv)")
        if not p:
            return
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["time", "level", "event", "server", "details"])
            for r in reversed(self.app.ctx.log.entries(100000)):
                w.writerow([r["ts"], r["level"], r["label"], r["alias"], r["detail"]])
        self.app.toast("Activity exported.", "success")
