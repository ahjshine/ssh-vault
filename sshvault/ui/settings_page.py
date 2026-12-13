"""Settings: one page, categories in a side list. Every control saves immediately."""
from __future__ import annotations

import os
import platform
import sys
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QDesktopServices, QFontDatabase, QKeySequence
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QKeySequenceEdit, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QScrollArea,
                               QSpinBox, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import APP_NAME, __version__, paths
from ..core import backup
from ..ssh.external import TERMINALS, available_terminals
from ..win import cli_integration, startup
from .theme import ACCENTS, THEME
from .widgets import Card, button, label


class SettingsPage(QWidget):
    CATS = ["General", "Appearance", "Connections", "Terminal", "Security", "Host keys", "Command line",
            "Backups", "Shortcuts", "Advanced", "About"]

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.ctx = app.ctx
        self.g = app.ctx.settings
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.cats = QListWidget()
        self.cats.setObjectName("nav")
        self.cats.setFixedWidth(180)
        for c in self.CATS:
            it = QListWidgetItem(c)
            it.setSizeHint(QSize(0, 34))
            self.cats.addItem(it)
        self.cats.setAccessibleName("Settings categories")
        self.stack = QStackedWidget()
        lay.addWidget(self.cats)
        lay.addWidget(self.stack, 1)
        self.built: set[str] = set()
        for _ in self.CATS:
            self.stack.addWidget(QWidget())          # each category is built the first time it is opened
        self.cats.currentRowChanged.connect(self._show)
        self.cats.setCurrentRow(0)

    def _build(self, i: int):
        name = self.CATS[i]
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QScrollArea.Shape.NoFrame)
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(28, 22, 28, 20)
        v.setSpacing(14)
        v.addWidget(label(name, "title"))
        getattr(self, "_" + name.lower().replace(" ", "_"))(v)
        v.addStretch()
        sc.setWidget(body)
        old = self.stack.widget(i)
        self.stack.insertWidget(i, sc)
        self.stack.removeWidget(old)
        old.deleteLater()
        self.built.add(name)

    def _show(self, i):
        if i < 0:
            return
        name = self.CATS[i]
        if name not in self.built:
            self._build(i)
        self.stack.setCurrentIndex(i)
        if name == "Host keys":
            self._fill_hosts()
        elif name == "Command line":
            self._fill_cli()
        elif name == "General":
            self._fill_startup()
        elif name == "Backups":
            self._fill_backups()

    def open_category(self, name: str):
        if name in self.CATS:
            self.cats.setCurrentRow(self.CATS.index(name))

    # ---------------------------------------------------------- helpers
    def _save(self, name, value, after=None):
        try:
            self.g.set(name, value)
        except ValueError as e:
            self.app.toast(str(e), "error")
            return
        self.ctx.save_settings()
        if after:
            after()

    def _check(self, form, name, text, after=None) -> QCheckBox:
        cb = QCheckBox(text)
        cb.setChecked(bool(getattr(self.g, name)))
        cb.toggled.connect(lambda v: self._save(name, v, after))
        form.addRow("", cb)
        return cb

    def _combo(self, form, name, text, items: dict, after=None) -> QComboBox:
        c = QComboBox()
        for k, v in items.items():
            c.addItem(v, k)
        c.setCurrentIndex(max(0, c.findData(getattr(self.g, name))))
        c.currentIndexChanged.connect(lambda *_: self._save(name, c.currentData(), after))
        form.addRow(text, c)
        return c

    def _spin(self, form, name, text, lo, hi, suffix="", special=None, after=None) -> QSpinBox:
        s = QSpinBox()
        s.setRange(lo, hi)
        s.setSuffix(suffix)
        if special:
            s.setSpecialValueText(special)
        s.setValue(getattr(self.g, name))
        s.valueChanged.connect(lambda v: self._save(name, v, after))
        form.addRow(text, s)
        return s

    @staticmethod
    def _form(v) -> QFormLayout:
        c = Card()
        f = QFormLayout()
        f.setVerticalSpacing(10)
        f.setHorizontalSpacing(18)
        c.lay.addLayout(f)
        v.addWidget(c)
        return f

    # ---------------------------------------------------------- general
    def _general(self, v):
        f = self._form(v)
        self.startup_cb = QCheckBox(f"Start {APP_NAME} when I sign in to Windows")
        self.startup_cb.setChecked(self.g.launch_at_login)
        self.startup_cb.toggled.connect(self._toggle_startup)
        f.addRow("", self.startup_cb)
        r = QHBoxLayout()
        self.startup_state = label("", "muted", wrap=True)
        r.addWidget(self.startup_state, 1)
        self.startup_repair = button("Repair", "refresh", slot=self._repair_startup)
        r.addWidget(self.startup_repair)
        f.addRow("Status", r)
        self._check(f, "start_minimized", "Start in the tray (window hidden, vault locked)")
        self._check(f, "close_to_tray", "Closing the window keeps SSH Vault running in the tray")
        self._check(f, "minimize_to_tray", "Minimizing hides the window to the tray")
        self._check(f, "confirm_exit", "Ask before exiting while sessions are open")
        self._check(f, "confirm_disconnect", "Ask before closing a connected terminal tab")
        self._combo(f, "landing_page", "Open on", {"overview": "Overview", "servers": "Servers",
                                                    "favorites": "Favorites", "sessions": "Active sessions"})

    def _fill_startup(self):
        st = startup.status()
        self.startup_state.setText(st.describe())
        self.startup_repair.setVisible(st.registered and not st.target_exists or
                                       (self.g.launch_at_login and not st.registered))
        self.startup_cb.blockSignals(True)
        self.startup_cb.setChecked(st.registered)
        self.startup_cb.blockSignals(False)

    def _toggle_startup(self, on: bool):
        try:
            startup.enable() if on else startup.disable()
        except OSError as e:
            self.app.toast(f"Could not change startup: {e}", "error")
        self._save("launch_at_login", on)
        self._fill_startup()

    def _repair_startup(self):
        startup.repair_if_stale(True)
        self._save("launch_at_login", True)
        self._fill_startup()

    # ------------------------------------------------------- appearance
    def _appearance(self, v):
        f = self._form(v)
        re = self.app.apply_theme
        self._combo(f, "theme", "Theme", {"system": "Match Windows", "light": "Light", "dark": "Dark"}, re)
        acc = QComboBox()
        for name, col in ACCENTS.items():
            acc.addItem(THEME.icon("star_fill", col), name, col)
        acc.setCurrentIndex(max(0, acc.findData(self.g.accent)))
        acc.currentIndexChanged.connect(lambda *_: self._save("accent", acc.currentData(), re))
        f.addRow("Accent colour", acc)
        self._spin(f, "font_size", "Text size", 8, 16, " pt", after=re)
        self._combo(f, "density", "Density", {"comfortable": "Comfortable", "compact": "Compact"}, re)
        self._check(f, "animations", "Animations (turn off to reduce motion)", re)

    # ------------------------------------------------------ connections
    def _connections(self, v):
        f = self._form(v)
        self._spin(f, "default_port", "Default port", 1, 65535)
        user = QLineEdit(self.g.default_username)
        user.editingFinished.connect(lambda: self._save("default_username", user.text().strip()))
        f.addRow("Default username", user)
        self._spin(f, "connect_timeout", "Connection timeout", 1, 300, " s")
        self._spin(f, "keepalive", "Keepalive interval", 0, 3600, " s", "Off")
        self._spin(f, "retries", "Retries", 0, 10)
        self._combo(f, "connection_method", "Open connections in", {"integrated": "Integrated terminal (recommended)",
                                                                     "external": "External terminal"})
        avail = available_terminals()
        terms = {k: v + ("" if avail.get(k) else " (not installed)") for k, v in TERMINALS.items()}
        self._combo(f, "external_terminal", "External terminal", terms)
        custom = QLineEdit(self.g.custom_terminal)
        custom.setPlaceholderText('e.g. alacritty.exe -e {command}')
        custom.setToolTip("{command} is replaced with the sv connect command; {alias} with the server command.")
        custom.editingFinished.connect(lambda: self._save("custom_terminal", custom.text()))
        f.addRow("Custom terminal", custom)
        self._check(f, "auto_start_tunnels", "Start a server's automatic port forwards when connecting")
        self._check(f, "close_idle_connections", "Disconnect a server when its last tab, transfer and forward close")
        self._check(f, "health_checks", "Check server reachability in the background", self.app.schedule_health)
        self._spin(f, "health_check_minutes", "Check every", 1, 1440, " min", after=self.app.schedule_health)

    # --------------------------------------------------------- terminal
    def _terminal(self, v):
        f = self._form(v)
        re = self.app.apply_terminal_settings
        self._combo(f, "terminal_theme", "Colour scheme", {"vault-dark": "Vault Dark", "vault-light": "Vault Light",
                                                            "campbell": "Campbell", "solarized-dark": "Solarized Dark"}, re)
        fonts = QComboBox()
        mono = [fam for fam in QFontDatabase.families() if QFontDatabase.isFixedPitch(fam)]
        for fam in sorted(set(mono + [self.g.terminal_font])):
            fonts.addItem(fam)
        fonts.setCurrentText(self.g.terminal_font)
        fonts.currentTextChanged.connect(lambda t: self._save("terminal_font", t, re))
        f.addRow("Font", fonts)
        self._spin(f, "terminal_font_size", "Font size", 7, 32, " pt", after=re)
        self._spin(f, "scrollback", "Scrollback", 500, 100000, " lines")
        f.addRow("", label("Scrollback applies to new tabs. Copy: Ctrl+Shift+C · Paste: Ctrl+Shift+V or "
                           "Shift+Insert · Scroll: Shift+PgUp/PgDn or the mouse wheel.", "muted", wrap=True))

    # --------------------------------------------------------- security
    def _security(self, v):
        f = self._form(v)
        self._spin(f, "auto_lock_minutes", "Lock after inactivity", 0, 1440, " min", "Never",
                   after=self.app.reset_idle)
        cap = self._spin(f, "max_unlock_minutes", "Maximum time unlocked", 0, 1440, " min", "No limit",
                         after=self.app.reset_idle)
        cap.setKeyboardTracking(False)
        self._spin(f, "max_session_minutes", "Integrated session limit", 0, 1440, " min", "No limit")
        self._check(f, "disconnect_on_lock", "Disconnect integrated sessions when the vault locks")
        self._check(f, "lock_on_session_lock", "Lock when Windows is locked or I switch user")
        self._spin(f, "clipboard_clear_seconds", "Clear copied passwords after", 0, 600, " s", "Never")
        self._check(f, "reveal_needs_master", "Ask for the master password before showing a saved password")
        self._combo(f, "cli_access", "Terminal commands may use the unlocked vault",
                    {"allow": "Yes", "confirm": "Ask me each time", "deny": "No access via the running app"})
        r = QHBoxLayout()
        v.addWidget(label("The maximum unlock time runs even while you work. The session limit applies to new "
                          "integrated connections, including transfers and tunnels. Disconnecting interrupts "
                          "transfers. External OpenSSH sessions stay open.", "muted", wrap=True))
        r.addWidget(button("Change master password…", "key", slot=self.app.change_master))
        r.addWidget(button("Lock now", "lock", slot=self.app.lock))
        r.addStretch()
        v.addLayout(r)
        v.addWidget(label("Windows Hello unlock is not available in this version. See Known limitations in the "
                          "documentation.", "muted", wrap=True))

    # -------------------------------------------------------- host keys
    def _host_keys(self, v):
        v.addWidget(label("Servers whose identity you have confirmed. If a server's key changes, SSH Vault blocks the "
                          "connection until you confirm the new key.", "muted", wrap=True))
        self.hosts = QTableWidget(0, 3)
        self.hosts.setHorizontalHeaderLabels(["Host", "Key type", "Fingerprint"])
        self.hosts.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.hosts.verticalHeader().hide()
        self.hosts.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.hosts.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.hosts.setMinimumHeight(300)
        v.addWidget(self.hosts)
        r = QHBoxLayout()
        r.addWidget(button("Forget selected", "delete", "danger", slot=self._forget_host))
        r.addStretch()
        v.addLayout(r)

    def _fill_hosts(self):
        es = self.ctx.hostkeys.entries()
        self.hosts.setRowCount(len(es))
        for i, e in enumerate(es):
            for j, val in enumerate((e.name, e.key_type, e.fingerprint)):
                self.hosts.setItem(i, j, QTableWidgetItem(val))

    def _forget_host(self):
        rows = sorted({i.row() for i in self.hosts.selectedIndexes()})
        names = [self.hosts.item(r, 0).text() for r in rows]
        if names and QMessageBox.question(self, "Forget host keys",
                                          "Forget the trusted keys of:\n" + "\n".join(names) +
                                          "\n\nYou will be asked to confirm them again on the next connection.") \
                == QMessageBox.StandardButton.Yes:
            for n in names:
                if self.ctx.hostkeys.remove(n):
                    self.ctx.log.add("hostkey_removed", detail=n)
            self._fill_hosts()

    # ----------------------------------------------------- command line
    def _command_line(self, v):
        v.addWidget(label("Optional: type a server's command (e.g. <b>webserver</b>) in PowerShell, Command Prompt, "
                          "Windows Terminal or Git Bash to connect. Also adds the <b>sv</b> tool "
                          "(sv list, sv ping, sv lock, sv lock --disconnect, sv unlock). Existing commands are never overwritten.",
                          wrap=True))
        f = self._form(v)
        self.cli_cb = QCheckBox("Enable terminal commands")
        self.cli_cb.setChecked(self.g.cli_enabled)
        self.cli_cb.toggled.connect(self._toggle_cli)
        f.addRow("", self.cli_cb)
        self.cli_state = label("", "muted", wrap=True)
        f.addRow("Status", self.cli_state)
        self.cli_table = QTableWidget(0, 3)
        self.cli_table.setHorizontalHeaderLabels(["Command", "State", "Details"])
        self.cli_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.cli_table.verticalHeader().hide()
        self.cli_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.cli_table.setMinimumHeight(240)
        v.addWidget(self.cli_table)
        r = QHBoxLayout()
        r.addWidget(button("Repair / regenerate", "refresh", slot=self._regen_cli))
        r.addWidget(button("Remove all commands", "delete", "danger", slot=lambda: self.cli_cb.setChecked(False)))
        r.addStretch()
        v.addLayout(r)
        if cli_integration.legacy_install_present():
            lr = Card()
            lr.lay.addWidget(label("SSH Manager 0.1 terminal commands are still installed. Your servers were "
                                   "copied into SSH Vault; the old vault file is left untouched.", "warning", True))
            lr.lay.addWidget(button("Remove old SSH Manager commands", "delete", slot=self._remove_legacy))
            v.addWidget(lr)
            self.legacy_card = lr

    def _fill_cli(self):
        home = self.ctx.home
        on = self.g.cli_enabled
        aliases = [s.alias for s in self.ctx.vault.list_servers()]
        reports = cli_integration.check(home, aliases) if on else []
        on_path = cli_integration.path_registered(home)
        self.cli_state.setText(("On. " if on else "Off. ") + ("Folder is on your PATH. New terminal windows pick up "
                                                               "changes." if on_path else
                                                               "Folder is not on your PATH." if on else ""))
        self.cli_table.setRowCount(len(reports))
        for i, r in enumerate(reports):
            st = {"ok": "Ready", "conflict": "Skipped (conflict)", "missing": "Missing — press Repair"}.get(r.state, r.state)
            for j, val in enumerate((r.alias, st, r.detail)):
                self.cli_table.setItem(i, j, QTableWidgetItem(val))

    def _toggle_cli(self, on: bool):
        home = self.ctx.home
        try:
            if on:
                self._save("cli_enabled", True)
                cli_integration.register_path(home)
                self.ctx.sync_aliases()
            else:
                cli_integration.remove_all(home)
                cli_integration.unregister_path(home)
                self._save("cli_enabled", False)
        except OSError as e:
            self.app.toast(f"Command-line integration: {e}", "error")
        self.ctx.log.add("settings", detail=f"terminal commands {'on' if on else 'off'}")
        self._fill_cli()

    def _regen_cli(self):
        if self.g.cli_enabled:
            cli_integration.register_path(self.ctx.home)
            rep = self.ctx.sync_aliases()
            bad = [r for r in rep if r.state != "ok"]
            self.app.toast(f"{len(rep) - len(bad)} commands ready" + (f", {len(bad)} skipped" if bad else "."),
                           "success" if not bad else "warning")
        self._fill_cli()

    def _remove_legacy(self):
        if QMessageBox.question(self, "Remove SSH Manager 0.1", "Remove the old ssh-mgr commands, PATH entry, "
                                "shortcut and program files?\n\nThe old vault file is kept.") \
                == QMessageBox.StandardButton.Yes:
            done = cli_integration.remove_legacy_install()
            self.app.toast("Removed: " + (", ".join(done) or "nothing found"), "success")
            self.legacy_card.hide()

    # ---------------------------------------------------------- backups
    def _backups(self, v):
        r = QHBoxLayout()
        r.addWidget(button("Create backup…", "export", "primary", slot=self.app.create_backup))
        r.addWidget(button("Restore from file…", "import", slot=self.app.restore_backup))
        r.addStretch()
        v.addLayout(r)
        f = self._form(v)
        self._combo(f, "auto_backup", "Automatic snapshots", {"off": "Off", "daily": "Daily", "weekly": "Weekly"})
        self._spin(f, "backup_retention", "Keep", 1, 365, " snapshots")
        loc = QHBoxLayout()
        self.backup_loc = label("", "muted")
        loc.addWidget(self.backup_loc, 1)
        loc.addWidget(button("Change…", "folder", slot=self._change_backup_dir))
        loc.addWidget(button("Open", "external", slot=lambda: self._open_dir(self.ctx.backup_dir)))
        f.addRow("Location", loc)
        f.addRow("", label("Snapshots are copies of the encrypted vault. Restoring one needs the master password "
                           "that was in use when it was made.", "muted", wrap=True))
        v.addWidget(label("Snapshots", "section"))
        self.snaps = QListWidget()
        self.snaps.setMinimumHeight(180)
        self.snaps.itemDoubleClicked.connect(lambda it: self.app.restore_backup(Path(it.data(Qt.ItemDataRole.UserRole))))
        v.addWidget(self.snaps)
        r2 = QHBoxLayout()
        r2.addWidget(button("Snapshot now", "add", slot=self._snapshot_now))
        r2.addWidget(button("Restore selected…", "history", slot=lambda: self.snaps.currentItem() and
                            self.app.restore_backup(Path(self.snaps.currentItem().data(Qt.ItemDataRole.UserRole)))))
        r2.addStretch()
        v.addLayout(r2)

    def _fill_backups(self):
        d = self.ctx.backup_dir
        self.backup_loc.setText(str(d))
        self.snaps.clear()
        if d.exists():
            for p in sorted(d.glob("*.vaultdb"), key=lambda p: p.stat().st_mtime, reverse=True):
                from datetime import datetime
                it_text = f"{p.name}   ·   {datetime.fromtimestamp(p.stat().st_mtime):%Y-%m-%d %H:%M}"
                from PySide6.QtWidgets import QListWidgetItem
                it = QListWidgetItem(THEME.icon("history"), it_text)
                it.setData(Qt.ItemDataRole.UserRole, str(p))
                self.snaps.addItem(it)

    def _snapshot_now(self):
        try:
            p = backup.snapshot(self.ctx.vault, self.ctx.backup_dir, prefix="manual")
            self.ctx.log.add("backup", detail=p.name)
            self.app.toast("Snapshot saved.", "success")
        except Exception as e:  # noqa: BLE001
            self.app.toast(f"Snapshot failed: {e}", "error")
        self._fill_backups()

    def _change_backup_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Backup folder", str(self.ctx.backup_dir))
        if d:
            self._save("backup_dir", d)
            self._fill_backups()

    @staticmethod
    def _open_dir(p: Path):
        p.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    # -------------------------------------------------------- shortcuts
    def _shortcuts(self, v):
        f = self._form(v)
        items = [("hotkey_quick_connect", "Quick Connect (anywhere in Windows)"),
                 ("shortcut_quick_connect", "Quick Connect (in the window)"), ("shortcut_lock", "Lock vault"),
                 ("shortcut_new_server", "Add server"), ("shortcut_next_session", "Next session tab"),
                 ("shortcut_prev_session", "Previous session tab"), ("shortcut_close_session", "Close session tab")]
        self.conflict_lbl = label("", "warning", wrap=True)
        for name, text in items:
            e = QKeySequenceEdit(QKeySequence(getattr(self.g, name)))
            e.setMaximumSequenceLength(1)
            e.setClearButtonEnabled(True)
            e.editingFinished.connect(lambda n=name, w=e: self._set_shortcut(n, w.keySequence().toString()))
            f.addRow(text, e)
        f.addRow("", self.conflict_lbl)
        f.addRow("", label("Leave a field empty to turn that shortcut off. In a terminal, Ctrl+letter keys always go "
                           "to the server (Ctrl+C, Ctrl+L…).", "muted", wrap=True))

    def _set_shortcut(self, name: str, seq: str):
        self._save(name, seq)
        conf = self.g.shortcut_conflicts()
        self.conflict_lbl.setText("" if not conf else
                                  "Conflicts: " + "; ".join(f"{a} and {b} both use {k}" for a, b, k in conf))
        self.app.apply_shortcuts()

    # --------------------------------------------------------- advanced
    def _advanced(self, v):
        f = self._form(v)
        f.addRow("Data folder", label(str(self.ctx.home), wrap=True))
        f.addRow("Vault file", label(str(self.ctx.vault_path), wrap=True))
        r = QHBoxLayout()
        r.addWidget(button("Open data folder", "folder", slot=lambda: self._open_dir(self.ctx.home)))
        r.addWidget(button("Move vault…", "external", slot=self._move_vault))
        r.addStretch()
        f.addRow("", r)
        self._combo(f, "log_level", "Diagnostics", {"info": "Normal", "debug": "Detailed (no secrets are logged)"})
        f.addRow("", button("Copy diagnostics", "copy", slot=self._diagnostics))
        v.addWidget(label("Reset", "section"))
        r2 = QHBoxLayout()
        r2.addWidget(button("Reset preferences…", "refresh", slot=self._reset_prefs))
        r2.addWidget(button("Reset application…", "delete", "danger", slot=self._reset_app))
        r2.addStretch()
        v.addLayout(r2)
        v.addWidget(label("Reset preferences keeps your servers. Reset application deletes the vault, keys, logs and "
                          "settings after a final snapshot is saved to the backup folder.", "muted", wrap=True))

    def _diagnostics(self):
        st = startup.status()
        txt = "\n".join([
            f"{APP_NAME} {__version__}", f"Python {sys.version.split()[0]}", f"Windows {platform.version()}",
            f"Frozen build: {paths.is_frozen()}", f"Data: {self.ctx.home}", f"Schema: {self._schema()}",
            f"Servers: {len(self.ctx.vault.list_servers())}", f"Vault unlocked: {self.ctx.vault.is_unlocked}",
            f"Startup: {st.describe()}", f"Terminal commands: {self.g.cli_enabled}",
            f"Log integrity: {self.ctx.log.verify()[0]}",
        ])
        self.app.copy_text(txt, "Diagnostics copied (no secrets included).", secret=False)

    def _schema(self):
        from ..core.db import schema_version
        return schema_version(self.ctx.vault.conn)

    def _move_vault(self):
        p, _ = QFileDialog.getSaveFileName(self, "Move vault to", str(self.ctx.vault_path), "Vault (*.db)")
        if not p or Path(p) == self.ctx.vault_path:
            return
        if QMessageBox.question(self, "Move vault", f"Move the vault to\n{p}\n\nSSH Vault will restart.") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            backup._sqlite_copy(self.ctx.vault_path, Path(p))
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Move vault", f"Could not copy the vault: {e}")
            return
        old = self.ctx.vault_path
        self._save("vault_path", p)
        QMessageBox.information(self, "Move vault", f"The vault was copied. The old file is kept at\n{old}\n"
                                "Delete it yourself once you have checked the new location works.")
        self.app.restart()

    def _reset_prefs(self):
        if QMessageBox.question(self, "Reset preferences", "Restore all preferences to their defaults? Servers and "
                                "passwords are not affected.") == QMessageBox.StandardButton.Yes:
            self.g.reset_preferences()
            self.ctx.save_settings()
            self.app.apply_theme()
            self.app.toast("Preferences reset. Some changes apply after restarting.", "success")

    def _reset_app(self):
        from PySide6.QtWidgets import QInputDialog
        text, ok = QInputDialog.getText(self, "Reset application",
                                        "This deletes all servers, passwords, keys, trusted hosts, the activity log and "
                                        "settings. A final encrypted snapshot is saved to the backup folder first.\n\n"
                                        "Type RESET to continue:")
        if ok and text.strip() == "RESET":
            if not self.app.confirm_master(self, "Enter your master password to reset SSH Vault."):
                return
            self.app.reset_application()

    # ------------------------------------------------------------ about
    def _about(self, v):
        c = Card()
        c.lay.addWidget(label(f"<b>{APP_NAME}</b> {__version__}"))
        c.lay.addWidget(label("A local, encrypted SSH connection manager for Windows. Your data never leaves this PC "
                              "unless you export it.", "muted", wrap=True))
        v.addWidget(c)
        v.addWidget(label("Open-source components", "section"))
        lic = [("Qt for Python (PySide6)", "LGPL-3.0"), ("Paramiko", "LGPL-2.1"), ("cryptography", "Apache-2.0 / BSD"),
               ("pyte", "LGPL-3.0"), ("Python", "PSF License"), ("OpenSSH for Windows (system, optional)", "BSD")]
        t = QTableWidget(len(lic), 2)
        t.setHorizontalHeaderLabels(["Component", "License"])
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        t.verticalHeader().hide()
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for i, (a, b) in enumerate(lic):
            t.setItem(i, 0, QTableWidgetItem(a))
            t.setItem(i, 1, QTableWidgetItem(b))
        t.setMinimumHeight(220)
        v.addWidget(t)
