"""Dialogs: unlock/setup, quick connect, bulk edit, master password, backup/restore, import."""
from __future__ import annotations

import base64
import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QRadioButton, QSpinBox, QStackedWidget, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from .. import APP_NAME
from ..core import backup, importers
from ..core.models import AUTH_LABELS, Server, ValidationError, validate_alias
from ..core.vault import VaultError, WrongPassword
from .theme import THEME, app_icon
from .widgets import PasswordField, SearchField, button, label


# ------------------------------------------------------------------ unlock
class UnlockPanel(QWidget):
    """Create or unlock the vault. Used as the window's lock screen and inside UnlockDialog."""
    unlocked = Signal()

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box = QFrame()
        box.setMaximumWidth(380)
        bl = QVBoxLayout(box)
        bl.setSpacing(10)
        ic = QLabel()
        ic.setPixmap(app_icon(True, THEME.accent).pixmap(56, 56))
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = label("", "title")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub = label("", "muted", wrap=True)
        self.sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pw = PasswordField("Master password")
        self.pw2 = PasswordField("Repeat master password")
        self.err = label("", "danger", wrap=True)
        self.err.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.btn = button("Unlock", kind="primary", slot=self.submit)
        self.meter = StrengthMeter()
        self.pw.textChanged.connect(self._strength)
        for w in (ic, self.title, self.sub, self.pw, self.meter, self.pw2, self.err, self.btn):
            bl.addWidget(w)
        lay.addWidget(box)
        self.pw.edit.returnPressed.connect(self.submit)
        self.pw2.edit.returnPressed.connect(self.submit)
        self.refresh()

    def refresh(self):
        setup = not self.app.ctx.vault.is_initialized()
        self.setup = setup
        self.title.setText("Create your vault" if setup else "SSH Vault is locked")
        self.sub.setText("Choose a master password. It encrypts every saved password and key on this PC. "
                         "It cannot be recovered if you forget it — keep a backup." if setup else
                         "Enter your master password to unlock.")
        self.pw2.setVisible(setup)
        self.meter.setVisible(setup)
        self.btn.setText("Create vault" if setup else "Unlock")
        self.err.setText("")
        self.pw.setText("")
        self.pw2.setText("")

    def focus(self):
        self.pw.setFocus()

    def _strength(self, text: str):
        if self.setup:
            self.meter.update_for(text, ["sshvault", "ssh vault", "vault", os.environ.get("USERNAME", "")], None)

    def submit(self):
        pw = self.pw.text()
        v = self.app.ctx.vault
        self.err.setText("")
        if self.setup:
            if pw != self.pw2.text():
                self.err.setText("The passwords do not match.")
                return
            self._strength(pw)
            if not self.meter.result.acceptable:
                self.err.setText("Choose a stronger master password (see the hints above).")
                return
            try:
                v.initialize(pw)
            except ValidationError as e:
                self.err.setText(str(e))
                return
            self.app.ctx.log.add("vault_created")
        else:
            if not pw:
                return
            self.btn.setEnabled(False)
            self.btn.setText("Unlocking…")
            self.repaint()
            try:
                v.unlock(pw)
            except WrongPassword as e:
                self.app.ctx.log.add("unlock_failed", level="warning")
                self.err.setText(str(e))
                self.pw.setText("")
                self.pw.setFocus()
                return
            finally:
                self.btn.setEnabled(True)
                self.btn.setText("Unlock")
            self.app.ctx.log.add("unlock")
        self.pw.setText("")
        self.pw2.setText("")
        self.unlocked.emit()


class UnlockDialog(QDialog):
    def __init__(self, app, parent=None, reason: str = ""):
        super().__init__(parent)
        self.setWindowTitle(f"Unlock {APP_NAME}")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        lay = QVBoxLayout(self)
        self.panel = UnlockPanel(app)
        if reason:
            self.panel.sub.setText(reason)
        self.panel.unlocked.connect(self.accept)
        lay.addWidget(self.panel)
        self.resize(420, 360)
        QTimer.singleShot(0, self.panel.focus)


class ConfirmMasterDialog(QDialog):
    def __init__(self, app, parent, text: str):
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("Confirm it's you")
        lay = QVBoxLayout(self)
        lay.addWidget(label(text, wrap=True))
        self.pw = PasswordField("Master password")
        self.err = label("", "danger")
        lay.addWidget(self.pw)
        lay.addWidget(self.err)
        row = QHBoxLayout(); row.addStretch()
        row.addWidget(button("Cancel", slot=self.reject))
        ok = button("Confirm", kind="primary", slot=self.check)
        ok.setDefault(True)
        row.addWidget(ok)
        lay.addLayout(row)
        self.pw.edit.returnPressed.connect(self.check)

    def check(self):
        if self.app.ctx.vault.verify_master(self.pw.text()):
            self.accept()
        else:
            self.err.setText("That master password is not correct.")


class StrengthMeter(QWidget):
    """Bar + label + list of problems for a candidate master password."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QProgressBar
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        row = QHBoxLayout()
        self.bar = QProgressBar()
        self.bar.setRange(0, 4)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.setAccessibleName("Password strength")
        self.text = label("", "muted")
        row.addWidget(self.bar, 1)
        row.addWidget(self.text)
        lay.addLayout(row)
        self.issues = label("", "warning", wrap=True)
        lay.addWidget(self.issues)
        self.result = None

    def update_for(self, pw: str, context: list[str], old: str | None):
        from ..core.password_policy import assess
        r = assess(pw, context, old)
        self.result = r
        col = THEME.c(["danger", "danger", "warning", "success", "success"][r.score])
        self.bar.setValue(r.score if pw else 0)
        self.bar.setStyleSheet(f"QProgressBar {{ border: none; background: {THEME.c('hover')}; border-radius: 3px; }}"
                               f"QProgressBar::chunk {{ background: {col}; border-radius: 3px; }}")
        # strength is given as text too, never by colour alone
        self.text.setText(r.label if pw else "")
        self.issues.setText("\n".join("• " + i for i in r.issues) if pw else "")
        self.issues.setVisible(bool(self.issues.text()))


def caps_lock_on() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.user32.GetKeyState(0x14) & 1)
    except (AttributeError, OSError):
        return False


def old_vault_copies(ctx) -> list[Path]:
    """Files that are complete copies of this vault and still open with the CURRENT (old) master password."""
    out = []
    if ctx.backup_dir.exists():
        out += sorted(ctx.backup_dir.glob("*.vaultdb"))
    out += sorted(ctx.vault_path.parent.glob(ctx.vault_path.name + ".pre-v*.bak"))
    return out


class ChangeMasterDialog(QDialog):
    """High-security master password change.

    - current password required; attempts are slowed down exponentially after mistakes
    - strength policy (length, common passwords, context words, reuse) with a live meter
    - new data key + re-encryption of every secret (default), optional stronger key derivation
    - one transaction with a self-check before commit; the old ciphertext is purged from the WAL
    - optional removal of older vault copies that still open with the old password
    """
    finished_ok = Signal(dict)

    def __init__(self, app, parent):
        super().__init__(parent)
        self.app = app
        self.ctx = app.ctx
        self.fails = 0
        self.wait_until = 0.0
        self.setWindowTitle("Change master password")
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        title = label("Change master password", "title")
        title.setMinimumWidth(500)     # width via content: a window minimum would disable the layout's minimum height
        lay.addWidget(title)
        lay.addWidget(label("It protects every saved secret and cannot be recovered — store it somewhere safe.",
                            "muted", wrap=True))
        f = QFormLayout()
        f.setVerticalSpacing(10)
        self.old = PasswordField("Current master password")
        self.new = PasswordField("At least 12 characters — e.g. four unrelated words")
        self.new2 = PasswordField("Type the new password again")
        for pf in (self.old, self.new, self.new2):
            pf.before_reveal = None
        f.addRow("Current", self.old)
        f.addRow("New", self.new)
        self.meter = StrengthMeter()
        f.addRow("", self.meter)
        f.addRow("Confirm", self.new2)
        self.match = label("", "muted")
        f.addRow("", self.match)
        lay.addLayout(f)
        self.caps = label("Caps Lock is on.", "warning")
        self.caps.hide()
        lay.addWidget(self.caps)

        lay.addWidget(label("Protection", "section"))
        self.rotate = QCheckBox("Re-encrypt all saved secrets with a new encryption key (recommended)")
        self.rotate.setChecked(True)
        self.rotate.setToolTip("Without this, an old copy of the vault file could still be opened with the old "
                               "password and would reveal secrets that have not changed since.")
        self.rotate.setText("Re-encrypt all secrets with a new key (recommended)")
        lay.addWidget(self.rotate)
        lay.addWidget(self._hint("Old copies of the vault can then no longer reveal secrets with the old password."))
        self.high = QCheckBox("Stronger protection against password guessing")
        self.high.setChecked(self.ctx.vault.kdf_profile() == "high")
        lay.addWidget(self.high)
        lay.addWidget(self._hint("Argon2id with 256 MiB instead of 64 MiB; unlocking takes about a second."))
        copies = old_vault_copies(self.ctx)
        self.copies = copies
        self.del_copies = QCheckBox(f"Delete {len(copies)} older vault cop{'ies' if len(copies) != 1 else 'y'}")
        self.del_copies.setVisible(bool(copies))
        self.del_copies.setToolTip("\n".join(str(p) for p in copies[:15]))
        lay.addWidget(self.del_copies)
        self.ssd = self._hint("Snapshots still open with the old password. On SSDs a delete is not guaranteed to be "
                              "unrecoverable. Exported .vault backups are not affected.")
        self.ssd.setVisible(bool(copies))
        lay.addWidget(self.ssd)

        self.err = label("", "danger", wrap=True)
        lay.addWidget(self.err)
        row = QHBoxLayout()
        self.busy = label("", "muted")
        row.addWidget(self.busy, 1)
        row.addWidget(button("Cancel", slot=self.reject))
        self.go_btn = button("Change password", kind="primary", slot=self.go)
        self.go_btn.setDefault(True)
        row.addWidget(self.go_btn)
        lay.addLayout(row)

        servers = self.ctx.vault.list_servers()
        self.context = ["sshvault", "ssh vault", "vault", os.environ.get("USERNAME", ""),
                        *[s.alias for s in servers], *[s.name for s in servers]]
        self.new.textChanged.connect(self._update)
        self.new2.textChanged.connect(self._update)
        self.old.textChanged.connect(self._update)
        self._caps_timer = QTimer(self, interval=300, timeout=lambda: self.caps.setVisible(caps_lock_on()))
        self._caps_timer.start()
        self._tick = QTimer(self, interval=250, timeout=self._update)
        self._update()

    @staticmethod
    def _hint(text: str) -> QLabel:
        lb = label(text, "muted", wrap=True)
        lb.setContentsMargins(24, 0, 0, 0)
        return lb

    def _update(self):
        import time
        new, new2 = self.new.text(), self.new2.text()
        self.meter.update_for(new, self.context, self.old.text() or None)
        if new2:
            same = new == new2
            self.match.setText("Passwords match." if same else "Passwords do not match.")
            self.match.setProperty("role", "success" if same else "danger")
            self.match.style().polish(self.match)
        else:
            self.match.setText("")
        left = self.wait_until - time.monotonic()
        if left > 0:
            self.go_btn.setEnabled(False)
            self.busy.setText(f"Too many attempts — wait {left:.0f} s")
            if not self._tick.isActive():
                self._tick.start()
            return
        if self._tick.isActive():
            self._tick.stop()
            self.busy.setText("")
        ok = bool(self.old.text()) and new == new2 and self.meter.result is not None and self.meter.result.acceptable
        self.go_btn.setEnabled(ok and not getattr(self, "_working", False))

    def go(self):
        import threading
        if not self.go_btn.isEnabled():
            return
        self.err.setText("")
        self._working = True
        self.go_btn.setEnabled(False)
        for w in (self.old, self.new, self.new2, self.rotate, self.high, self.del_copies):
            w.setEnabled(False)
        self.busy.setText("Re-encrypting and verifying…" if self.rotate.isChecked() else "Verifying…")
        self.setCursor(Qt.CursorShape.WaitCursor)
        box: dict = {}
        old, new = self.old.text(), self.new.text()
        rotate, profile = self.rotate.isChecked(), "high" if self.high.isChecked() else "standard"

        def work():
            try:
                box["r"] = self.ctx.vault.change_master(old, new, rotate_key=rotate, kdf_profile=profile)
            except BaseException as e:  # noqa: BLE001
                box["e"] = e
        th = threading.Thread(target=work, daemon=True)
        th.start()

        def poll():
            if th.is_alive():
                return
            timer.stop()
            self._done(box)
        timer = QTimer(self, interval=50, timeout=poll)
        timer.start()

    def _done(self, box: dict):
        import time
        self._working = False
        self.unsetCursor()
        for w in (self.old, self.new, self.new2, self.rotate, self.high, self.del_copies):
            w.setEnabled(True)
        self.busy.setText("")
        e = box.get("e")
        if e is not None:
            if isinstance(e, WrongPassword):
                self.fails += 1
                self.ctx.log.add("unlock_failed", detail="change master password: wrong current password",
                                 level="warning")
                delay = min(30, 2 ** self.fails) if self.fails >= 2 else 0
                self.wait_until = time.monotonic() + delay
                self.err.setText("The current master password is not correct." +
                                 (f" Wait {delay} s before trying again." if delay else ""))
                self.old.setText("")
                self.old.setFocus()
            else:
                self.err.setText(f"Nothing was changed. {e}")
            self._update()
            return
        r = box["r"]
        deleted = 0
        if self.del_copies.isChecked():
            for p in self.copies:
                try:
                    p.unlink()
                    deleted += 1
                except OSError:
                    pass
        r["deleted_copies"] = deleted
        self.old.setText("")
        self.new.setText("")
        self.new2.setText("")
        self.ctx.log.add("master_changed", detail=(f"new data key, {r['secrets']} secrets re-encrypted"
                                                   if r["rotated"] else "data key kept")
                         + f"; key derivation: {r['profile']}" + (f"; {deleted} old copies deleted" if deleted else ""))
        self.result_info = r
        self.accept()


# ----------------------------------------------------------- quick connect
class QuickConnect(QDialog):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("Quick Connect")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setMinimumWidth(520)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame()
        frame.setProperty("role", "card")
        outer.addWidget(frame)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 12, 12, 12)
        self.search = SearchField("Search servers by name, command, host or tag")
        self.list = QListWidget()
        self.list.setMinimumHeight(300)
        self.list.setStyleSheet("QListWidget { border: none; }")
        hint = label("Enter to connect · Shift+Enter for external terminal · Esc to close", "muted")
        lay.addWidget(self.search)
        lay.addWidget(self.list)
        lay.addWidget(hint)
        self.search.textChanged.connect(self.fill)
        self.search.returnPressed.connect(self.go)
        self.list.itemActivated.connect(lambda *_: self.go())
        self.fill()
        self.search.setFocus()

    def fill(self):
        q = self.search.text()
        servers = [s for s in self.app.ctx.vault.list_servers() if s.matches(q)]
        recent = {a.lower(): i for i, a in enumerate(self.app.ctx.settings.recent)}
        servers.sort(key=lambda s: (not s.favorite, recent.get(s.alias.lower(), 99), s.name.lower()))
        self.list.clear()
        for s in servers:
            it = QListWidgetItem(THEME.icon("star_fill" if s.favorite else "terminal",
                                            THEME.c("accent") if s.favorite else None),
                                 f"{s.name}    {s.target}" + (f"    · {s.environment}" if s.environment else ""))
            it.setData(Qt.ItemDataRole.UserRole, s.id)
            it.setToolTip(f"Command: {s.alias}")
            self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.search.hasFocus():
            r = self.list.currentRow() + (1 if e.key() == Qt.Key.Key_Down else -1)
            self.list.setCurrentRow(max(0, min(self.list.count() - 1, r)))
            return
        super().keyPressEvent(e)

    def go(self):
        it = self.list.currentItem()
        if not it:
            return
        from PySide6.QtWidgets import QApplication
        external = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        sid = it.data(Qt.ItemDataRole.UserRole)
        self.accept()
        self.app.connect_server(self.app.ctx.vault.get_by_id(sid), external=external or None)


# --------------------------------------------------------------- bulk edit
class BulkEditDialog(QDialog):
    def __init__(self, app, parent, servers: list[Server]):
        super().__init__(parent)
        self.app, self.servers = app, servers
        self.setWindowTitle(f"Edit {len(servers)} servers")
        f = QFormLayout(self)
        f.setVerticalSpacing(10)
        f.addRow(label("Only the fields you tick are changed.", "muted"))
        self.fields = {}

        def row(name, text, w):
            cb = QCheckBox(text)
            w.setEnabled(False)
            cb.toggled.connect(w.setEnabled)
            self.fields[name] = (cb, w)
            f.addRow(cb, w)
        self.env = QComboBox(); self.env.setEditable(True)
        self.env.addItems(sorted({s.environment for s in app.ctx.vault.list_servers() if s.environment}))
        row("environment", "Environment", self.env)
        self.add_tags = QLineEdit(); self.add_tags.setPlaceholderText("comma separated")
        row("add_tags", "Add tags", self.add_tags)
        self.rm_tags = QLineEdit(); self.rm_tags.setPlaceholderText("comma separated")
        row("rm_tags", "Remove tags", self.rm_tags)
        self.user = QLineEdit()
        row("username", "Username", self.user)
        self.port = QSpinBox(); self.port.setRange(1, 65535); self.port.setValue(22)
        row("port", "Port", self.port)
        self.fav = QComboBox(); self.fav.addItems(["Add to Favorites", "Remove from Favorites"])
        row("favorite", "Favorites", self.fav)
        self.err = label("", "danger", wrap=True)
        f.addRow(self.err)
        r = QHBoxLayout(); r.addStretch()
        r.addWidget(button("Cancel", slot=self.reject))
        r.addWidget(button("Apply to all", kind="primary", slot=self.apply))
        f.addRow(r)

    def apply(self):
        on = {k: cb.isChecked() for k, (cb, _) in self.fields.items()}
        add = [t.strip() for t in self.add_tags.text().split(",") if t.strip()]
        rm = {t.strip().lower() for t in self.rm_tags.text().split(",") if t.strip()}
        try:
            for s in self.servers:
                if on["environment"]:
                    s.environment = self.env.currentText()
                if on["add_tags"]:
                    s.tags = s.tags + add
                if on["rm_tags"]:
                    s.tags = [t for t in s.tags if t.lower() not in rm]
                if on["username"]:
                    s.username = self.user.text()
                if on["port"]:
                    s.port = self.port.value()
                if on["favorite"]:
                    s.favorite = self.fav.currentIndex() == 0
                self.app.ctx.vault.update_server(s)
                self.app.ctx.log.add("server_updated", s.alias, "bulk edit")
        except ValidationError as e:
            self.err.setText(f"{s.name}: {e}")
            return
        self.accept()


# ------------------------------------------------------------------ backup
class BackupDialog(QDialog):
    def __init__(self, app, parent):
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("Create backup")
        f = QFormLayout(self)
        f.setVerticalSpacing(10)
        f.addRow(label("A .vault backup contains all servers with their passwords and keys, trusted host keys and "
                       "your preferences, encrypted with the backup password below. Use it to move to another PC.",
                       wrap=True))
        self.pw = PasswordField("At least 8 characters")
        self.pw2 = PasswordField()
        self.inc_settings = QCheckBox("Include preferences")
        self.inc_settings.setChecked(True)
        f.addRow("Backup password", self.pw)
        f.addRow("Repeat password", self.pw2)
        f.addRow("", self.inc_settings)
        self.err = label("", "danger", wrap=True)
        f.addRow(self.err)
        r = QHBoxLayout(); r.addStretch()
        r.addWidget(button("Cancel", slot=self.reject))
        r.addWidget(button("Choose location and save…", kind="primary", slot=self.go))
        f.addRow(r)

    def go(self):
        if self.pw.text() != self.pw2.text():
            self.err.setText("The passwords do not match.")
            return
        if len(self.pw.text()) < 8:
            self.err.setText("Use at least 8 characters.")
            return
        from datetime import date
        path, _ = QFileDialog.getSaveFileName(self, "Save backup", str(Path.home() / "Documents" /
                                              f"ssh-vault-{date.today()}.vault"), "SSH Vault backup (*.vault)")
        if not path:
            return
        ctx = self.app.ctx
        from dataclasses import asdict
        prefs = {k: v for k, v in asdict(ctx.settings).items() if k not in ctx.settings.NON_PREFERENCE} \
            if self.inc_settings.isChecked() else {}
        try:
            data = backup.create_portable(ctx.vault, self.pw.text(), ctx.hostkeys.text(), prefs)
            Path(path).write_bytes(data)
            backup.open_portable(Path(path).read_bytes(), self.pw.text())    # verify what was written
        except Exception as e:  # noqa: BLE001
            self.err.setText(f"Backup failed: {e}")
            return
        ctx.log.add("backup", detail=Path(path).name)
        self.saved_path = path
        self.accept()


class RestoreDialog(QDialog):
    """Open a .vault backup (password) or .vaultdb snapshot (master password of that time), preview, restore."""

    def __init__(self, app, parent, path: Path):
        super().__init__(parent)
        self.app, self.path = app, path
        self.contents = None
        self.setWindowTitle("Restore backup")
        self.resize(620, 520)
        lay = QVBoxLayout(self)
        snap = path.suffix.lower() == ".vaultdb"
        lay.addWidget(label(f"<b>{path.name}</b>"))
        lay.addWidget(label("Enter the master password that was in use when this snapshot was made." if snap else
                            "Enter the password you chose when creating this backup.", "muted", wrap=True))
        r = QHBoxLayout()
        self.pw = PasswordField("Password")
        r.addWidget(self.pw, 1)
        r.addWidget(button("Open and verify", slot=self.open_))
        lay.addLayout(r)
        self.info = label("", wrap=True)
        lay.addWidget(self.info)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Name", "Command", "Address", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        lay.addWidget(self.table, 1)
        mrow = QHBoxLayout()
        mrow.addWidget(QLabel("If a command already exists:"))
        self.mode = QComboBox()
        self.mode.addItem("Keep my current server", "skip")
        self.mode.addItem("Replace it with the backup", "overwrite")
        self.mode.addItem("Keep both (rename the restored one)", "rename")
        mrow.addWidget(self.mode, 1)
        lay.addLayout(mrow)
        self.hosts = QCheckBox("Also restore trusted host keys (only adds hosts you don't have yet)")
        self.hosts.setChecked(True)
        self.prefs = QCheckBox("Also restore preferences")
        lay.addWidget(self.hosts)
        lay.addWidget(self.prefs)
        lay.addWidget(label("A snapshot of your current vault is saved first, so a restore can be undone.", "muted",
                            wrap=True))
        b = QHBoxLayout(); b.addStretch()
        b.addWidget(button("Cancel", slot=self.reject))
        self.go_btn = button("Restore", kind="primary", slot=self.go)
        self.go_btn.setEnabled(False)
        b.addWidget(self.go_btn)
        lay.addLayout(b)
        self.pw.edit.returnPressed.connect(self.open_)
        self.snap = snap

    def open_(self):
        try:
            data = self.path.read_bytes()
            self.contents = (backup.open_snapshot(self.path, self.pw.text()) if self.snap
                             else backup.open_portable(data, self.pw.text()))
        except (WrongPassword, VaultError) as e:
            self.info.setText(f"<span style='color:{THEME.c('danger')}'>{e}</span>")
            return
        except Exception as e:  # noqa: BLE001
            self.info.setText(f"<span style='color:{THEME.c('danger')}'>Could not read this file: {e}</span>")
            return
        c = self.contents
        self.info.setText(f"<span style='color:{THEME.c('success')}'>Integrity verified.</span> "
                          f"{len(c.servers)} servers · created {c.created or 'unknown'} · app {c.app_version}")
        self.table.setRowCount(len(c.servers))
        v = self.app.ctx.vault
        for i, s in enumerate(c.servers):
            exists = v.get(s["alias"]) is not None
            for j, val in enumerate((s.get("name", ""), s["alias"], f"{s.get('username', '')}@{s.get('host') or s.get('host_ip', '')}",
                                     "Already exists" if exists else "New")):
                self.table.setItem(i, j, QTableWidgetItem(val))
        self.prefs.setEnabled(bool(c.settings))
        self.hosts.setEnabled(bool(c.known_hosts))
        self.go_btn.setEnabled(True)

    def go(self):
        ctx = self.app.ctx
        try:
            self.result = backup.restore(ctx.vault, self.contents, ctx.backup_dir, self.mode.currentData())
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Restore failed", f"Nothing was changed.\n\n{e}")
            return
        if self.hosts.isChecked() and self.contents.known_hosts:
            self.result["hosts"] = ctx.hostkeys.merge_text(self.contents.known_hosts)
        if self.prefs.isChecked() and self.contents.settings:
            for k, val in self.contents.settings.items():
                try:
                    ctx.settings.set(k, val)
                except (ValueError, AttributeError):
                    pass
            ctx.save_settings()
        ctx.log.add("restore", detail=f"{self.path.name}: +{len(self.result['added'])} "
                                      f"~{len(self.result['updated'])} ={len(self.result['skipped'])}")
        self.accept()


# ------------------------------------------------------------------ import
class ImportWizard(QDialog):
    """Pick a file -> (map CSV columns) -> preview with validation and conflicts -> import -> results."""

    def __init__(self, app, parent, path: Path | None = None):
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("Import servers")
        self.resize(860, 600)
        self.path: Path | None = None
        self.candidates: list[dict] = []
        self.csv_rows: list[list[str]] = []
        lay = QVBoxLayout(self)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)

        # page 0: choose
        p0 = QWidget(); l0 = QVBoxLayout(p0)
        l0.addWidget(label("Import servers", "title"))
        l0.addWidget(label("Choose a file to import. Supported: CSV, TXT credential lists, JSON, OpenSSH config "
                           "(~/.ssh/config), SSH Vault backups (.vault) and SSH Manager 0.1 exports.", "muted", wrap=True))
        r = QHBoxLayout()
        r.addWidget(button("Choose file…", "folder", "primary", slot=self.choose))
        ssh_cfg = Path.home() / ".ssh" / "config"
        if ssh_cfg.exists():
            r.addWidget(button("Import ~/.ssh/config", "import", slot=lambda: self.load(ssh_cfg)))
        r.addStretch()
        l0.addLayout(r)
        l0.addStretch()
        self.stack.addWidget(p0)

        # page 1: CSV mapping
        p1 = QWidget(); l1 = QVBoxLayout(p1)
        l1.addWidget(label("Match the columns", "section"))
        l1.addWidget(label("Tell SSH Vault which column holds which value. Columns were matched automatically "
                           "where possible.", "muted", wrap=True))
        self.map_form = QFormLayout()
        l1.addLayout(self.map_form)
        self.sample = QTableWidget()
        self.sample.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        l1.addWidget(self.sample, 1)
        b1 = QHBoxLayout(); b1.addStretch()
        b1.addWidget(button("Back", slot=lambda: self.stack.setCurrentIndex(0)))
        b1.addWidget(button("Preview", kind="primary", slot=self.mapped))
        l1.addLayout(b1)
        self.stack.addWidget(p1)

        # page 2: preview
        p2 = QWidget(); l2 = QVBoxLayout(p2)
        self.pv_title = label("Preview", "section")
        l2.addWidget(self.pv_title)
        l2.addWidget(label("Untick rows you don't want. You can edit the command, name, host and user by "
                           "double-clicking a cell.", "muted", wrap=True))
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["", "Name", "Command", "Host", "User", "Sign-in", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.itemChanged.connect(self._edited)
        l2.addWidget(self.table, 1)
        cr = QHBoxLayout()
        cr.addWidget(QLabel("If a command already exists:"))
        self.mode = QComboBox()
        self.mode.addItem("Skip it", "skip")
        self.mode.addItem("Replace the existing server", "overwrite")
        self.mode.addItem("Import as a new server with a different command", "rename")
        cr.addWidget(self.mode, 1)
        l2.addLayout(cr)
        b2 = QHBoxLayout(); b2.addStretch()
        b2.addWidget(button("Back", slot=lambda: self.stack.setCurrentIndex(0)))
        self.import_btn = button("Import", kind="primary", slot=self.do_import)
        b2.addWidget(self.import_btn)
        l2.addLayout(b2)
        self.stack.addWidget(p2)

        # page 3: results
        p3 = QWidget(); l3 = QVBoxLayout(p3)
        l3.addWidget(label("Import finished", "title"))
        self.res = label("", wrap=True)
        l3.addWidget(self.res)
        self.del_box = QFrame(); dl = QVBoxLayout(self.del_box); dl.setContentsMargins(0, 0, 0, 0)
        dl.addWidget(label("The source file still contains passwords in plain text. You can delete it now. "
                           "Note: on SSDs and modern file systems a normal delete cannot guarantee the data is "
                           "unrecoverable.", "warning", wrap=True))
        dl.addWidget(button("Delete the source file…", "delete", "danger", slot=self.delete_source))
        l3.addWidget(self.del_box)
        l3.addStretch()
        b3 = QHBoxLayout(); b3.addStretch(); b3.addWidget(button("Done", kind="primary", slot=self.accept))
        l3.addLayout(b3)
        self.stack.addWidget(p3)
        if path:
            QTimer.singleShot(0, lambda: self.load(path))

    def choose(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose file to import", str(Path.home()),
                                           "Server lists (*.csv *.txt *.json *.vault *.sshmgr config);;All files (*)")
        if p:
            self.load(Path(p))

    def load(self, path: Path):
        self.path = path
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as e:
            QMessageBox.warning(self, "Import", str(e))
            return
        kind = importers.detect_kind(path, text)
        self.kind = kind
        try:
            if kind == "backup":
                d = RestoreDialog(self.app, self, path)
                if d.exec():
                    self._show_results(d.result)
                return
            if kind == "csv":
                hdr, rows = importers.read_csv(text)
                self._setup_mapping(hdr, rows)
                return
            if kind == "json":
                self.candidates = importers.parse_json(text)
            elif kind == "ssh_config":
                self.candidates = importers.parse_ssh_config(text)
            else:
                self.candidates = importers.parse_txt(text)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Import", f"Could not read this file: {e}")
            return
        self._preview()

    def _setup_mapping(self, hdr, rows):
        self.csv_rows = rows
        self.csv_hdr = hdr
        while self.map_form.rowCount():
            self.map_form.removeRow(0)
        guess = importers.guess_mapping(hdr)
        self.map_boxes = {}
        for f in importers.FIELDS:
            cb = QComboBox()
            cb.addItem("— not in file —", None)
            for i, h in enumerate(hdr):
                cb.addItem(h or f"Column {i + 1}", i)
            if guess.get(f) is not None:
                cb.setCurrentIndex(guess[f] + 1)
            self.map_boxes[f] = cb
            self.map_form.addRow(importers.FIELD_LABELS[f], cb)
        self.sample.setColumnCount(len(hdr))
        self.sample.setHorizontalHeaderLabels(hdr)
        self.sample.setRowCount(min(5, len(rows)))
        for i, r in enumerate(rows[:5]):
            for j, v in enumerate(r[:len(hdr)]):
                self.sample.setItem(i, j, QTableWidgetItem("••••" if guess.get("password") == j and v else v))
        self.stack.setCurrentIndex(1)

    def mapped(self):
        m = {f: cb.currentData() for f, cb in self.map_boxes.items()}
        if m.get("host") is None:
            QMessageBox.information(self, "Import", "Choose which column holds the host or IP address.")
            return
        self.candidates = importers.from_mapped_rows(self.csv_rows, m)
        self._preview()

    def _preview(self):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.candidates))
        existing = {s.alias.lower() for s in self.app.ctx.vault.list_servers()}
        seen = set()
        for i, c in enumerate(self.candidates):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            status = self._status(c, existing, seen)
            chk.setCheckState(Qt.CheckState.Unchecked if c["problem"] else Qt.CheckState.Checked)
            self.table.setItem(i, 0, chk)
            for j, key in enumerate(("name", "alias", "host", "username"), start=1):
                self.table.setItem(i, j, QTableWidgetItem(str(c[key])))
            auth = QTableWidgetItem(AUTH_LABELS.get(c["auth_type"], c["auth_type"]))
            auth.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.table.setItem(i, 5, auth)
            st = QTableWidgetItem(status)
            st.setFlags(Qt.ItemFlag.ItemIsEnabled)
            st.setForeground(THEME_COLOR("danger" if c["problem"] else ("warning" if "exists" in status else "success")))
            self.table.setItem(i, 6, st)
        self.table.blockSignals(False)
        n_ok = sum(1 for c in self.candidates if not c["problem"])
        self.pv_title.setText(f"Preview — {len(self.candidates)} found, {n_ok} ready to import")
        self.stack.setCurrentIndex(2)

    @staticmethod
    def _status(c, existing, seen) -> str:
        if c["problem"]:
            return c["problem"]
        a = c["alias"].lower()
        if a in seen:
            return "Duplicate in this file"
        seen.add(a)
        return "Command already exists" if a in existing else "Ready"

    def _edited(self, item: QTableWidgetItem):
        col = item.column()
        if col not in (1, 2, 3, 4):
            return
        c = self.candidates[item.row()]
        key = {1: "name", 2: "alias", 3: "host", 4: "username"}[col]
        c[key] = item.text().strip()
        c["problem"] = importers.check(c) if not c.get("source_key_path") or c["secret_b64"] else c["problem"]
        self._preview()

    def do_import(self):
        chosen = [c for i, c in enumerate(self.candidates)
                  if self.table.item(i, 0).checkState() == Qt.CheckState.Checked and not c["problem"]]
        if not chosen:
            QMessageBox.information(self, "Import", "Nothing selected to import.")
            return
        # resolve duplicates inside the file by renaming
        aliases = set()
        for c in chosen:
            base, n = c["alias"], 2
            while c["alias"].lower() in aliases:
                c["alias"] = f"{base}-{n}"
                n += 1
            aliases.add(c["alias"].lower())
        try:
            res = self.app.ctx.vault.import_records(chosen, self.mode.currentData())
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(self, "Import failed", f"Nothing was imported.\n\n{e}")
            return
        self.app.ctx.log.add("import", detail=f"{self.path.name if self.path else ''}: +{len(res['added'])}")
        self._show_results(res, plaintext=self.kind in ("csv", "txt", "json") and
                           any(c.get("secret_b64") and c["auth_type"] == "PASSWORD" for c in chosen))

    def _show_results(self, res: dict, plaintext: bool = False):
        parts = [f"<b>{len(res['added'])}</b> added", f"<b>{len(res['updated'])}</b> replaced",
                 f"<b>{len(res['skipped'])}</b> skipped (already existed)"]
        if res.get("renamed"):
            parts.append(f"<b>{len(res['renamed'])}</b> renamed: " + ", ".join(res["renamed"]))
        if res.get("hosts"):
            parts.append(f"{res['hosts']} trusted host keys added")
        self.res.setText("<br>".join(parts))
        self.del_box.setVisible(plaintext)
        self.stack.setCurrentIndex(3)

    def delete_source(self):
        if not self.path:
            return
        if QMessageBox.question(self, "Delete source file",
                                f"Delete {self.path}?\n\nThis is a normal delete. It can't guarantee the data is "
                                "unrecoverable on SSDs.") == QMessageBox.StandardButton.Yes:
            try:
                self.path.unlink()
                self.del_box.hide()
            except OSError as e:
                QMessageBox.warning(self, "Delete", str(e))


def THEME_COLOR(key: str):
    from PySide6.QtGui import QColor
    return QColor(THEME.c(key))
