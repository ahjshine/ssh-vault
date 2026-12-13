"""Add / edit a server. Basic fields first; everything else in collapsible sections."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QRadioButton, QScrollArea, QSpinBox, QTableWidget,
                               QTableWidgetItem, QToolButton, QVBoxLayout, QWidget, QFileDialog, QAbstractItemView)

from ..core.models import (AUTH_AGENT, AUTH_INTERACTIVE, AUTH_KEY, AUTH_PASSWORD, TUNNEL_KINDS, Server, ServerOptions,
                           ServerSecrets, Tunnel, ValidationError, slug_alias, validate_alias, validate_private_key)
from ..ssh.external import TERMINALS


def confirm_exposed(parent, t) -> bool:
    """Explicit approval before a forward listens on a non-loopback address (other devices can use it)."""
    from PySide6.QtWidgets import QMessageBox
    side = "the server" if t.kind == "R" else "this PC"
    return QMessageBox.warning(
        parent, "Open a forward to the network?",
        f"'{t.name or t.describe()}' will listen on {t.bind_host}:{t.bind_port} on {side}. Other devices that can "
        f"reach that address will be able to use this forward without signing in.\n\nAllow this?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes
from .theme import TAG_COLORS, THEME
from .widgets import Collapsible, PasswordField, button, label, tool


class KeyDropZone(QFrame):
    loaded = Signal(bytes, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setProperty("role", "card")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        ic = QLabel()
        ic.setPixmap(THEME.icon("key", THEME.c("muted"), 20).pixmap(20, 20))
        self.text = label("Drop a private key file here, or choose one.", "muted", wrap=True)
        lay.addWidget(ic)
        lay.addWidget(self.text, 1)
        lay.addWidget(button("Choose file…", "folder", slot=self.choose))

    def choose(self):
        p, _ = QFileDialog.getOpenFileName(self, "Choose private key", str(Path.home() / ".ssh"),
                                           "Private keys (*.pem *.key id_* *);;All files (*)")
        if p:
            self.load(Path(p))

    def load(self, p: Path):
        try:
            data = validate_private_key(p.read_bytes())
        except (OSError, ValidationError) as e:
            QMessageBox.warning(self, "Private key", str(e))
            return
        self.loaded.emit(data, p.name)

    def set_status(self, text: str):
        self.text.setText(text)
        self.text.setProperty("role", "")
        self.text.style().polish(self.text)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and len(e.mimeData().urls()) == 1:
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.load(Path(e.mimeData().urls()[0].toLocalFile()))


def _opt_spin(lo: int, hi: int, default_text: str, suffix: str = "") -> QSpinBox:
    sp = QSpinBox()
    sp.setRange(lo - 1, hi)
    sp.setSpecialValueText(default_text)
    sp.setSuffix(suffix)
    sp.setValue(lo - 1)
    return sp


def _spin_val(sp: QSpinBox):
    return None if sp.value() == sp.minimum() else sp.value()


class TunnelEditor(QDialog):
    def __init__(self, parent, t: Tunnel):
        super().__init__(parent)
        self.setWindowTitle("Port forward")
        self.t = t
        f = QFormLayout(self)
        f.setVerticalSpacing(10)
        self.name = QLineEdit(t.name)
        self.name.setPlaceholderText("e.g. Database")
        self.kind = QComboBox()
        for k, v in TUNNEL_KINDS.items():
            self.kind.addItem({"L": "Local — reach a remote service from this PC",
                               "R": "Remote — expose a service on this PC to the server",
                               "D": "Dynamic — SOCKS proxy through the server"}[k], k)
        self.kind.setCurrentIndex(list(TUNNEL_KINDS).index(t.kind))
        self.bind_host = QLineEdit(t.bind_host)
        self.bind_port = QSpinBox(); self.bind_port.setRange(1, 65535); self.bind_port.setValue(t.bind_port or 8080)
        self.dest_host = QLineEdit(t.dest_host or "127.0.0.1")
        self.dest_port = QSpinBox(); self.dest_port.setRange(1, 65535); self.dest_port.setValue(t.dest_port or 80)
        self.auto = QCheckBox("Start automatically when connecting to this server")
        self.auto.setChecked(t.auto_start)
        self.warn = label("", "warning", wrap=True)
        f.addRow("Name", self.name)
        f.addRow("Type", self.kind)
        self.bind_lbl, self.dest_lbl = QLabel("Listen on"), QLabel("Forward to")
        row = QHBoxLayout(); row.addWidget(self.bind_host, 1); row.addWidget(QLabel(":")); row.addWidget(self.bind_port)
        f.addRow(self.bind_lbl, row)
        row2 = QHBoxLayout(); row2.addWidget(self.dest_host, 1); row2.addWidget(QLabel(":")); row2.addWidget(self.dest_port)
        self.dest_w = QWidget(); self.dest_w.setLayout(row2)
        f.addRow(self.dest_lbl, self.dest_w)
        f.addRow("", self.auto)
        f.addRow("", self.warn)
        bb = QHBoxLayout(); bb.addStretch()
        bb.addWidget(button("Cancel", slot=self.reject))
        ok = button("Save", kind="primary", slot=self.accept_)
        ok.setDefault(True)
        bb.addWidget(ok)
        f.addRow(bb)
        self.kind.currentIndexChanged.connect(self._update)
        self.bind_host.textChanged.connect(self._update)
        self._update()

    def _update(self):
        k = self.kind.currentData()
        self.dest_w.setVisible(k != "D")
        self.dest_lbl.setVisible(k != "D")
        self.bind_lbl.setText("Listen on (server)" if k == "R" else "Listen on (this PC)")
        self.dest_lbl.setText("Forward to (this PC side)" if k == "R" else "Forward to (from the server)")
        from ..core.models import is_loopback
        exposed = not is_loopback(self.bind_host.text())
        self.warn.setText("Listening on a non-loopback address lets other devices on the network use this forward."
                          if exposed else "")

    def accept_(self):
        t = Tunnel(server_id=self.t.server_id, id=self.t.id, kind=self.kind.currentData(), name=self.name.text(),
                   bind_host=self.bind_host.text().strip() or "127.0.0.1", bind_port=self.bind_port.value(),
                   dest_host=self.dest_host.text().strip(), dest_port=self.dest_port.value(),
                   auto_start=self.auto.isChecked())
        from ..core.models import validate_tunnel
        try:
            self.result_tunnel = validate_tunnel(t)
        except ValidationError as e:
            self.warn.setText(str(e))
            return
        if t.exposes_network and t.auto_start and not confirm_exposed(self, t):
            return
        self.accept()


class ServerEditor(QDialog):
    def __init__(self, parent, app, server: Server | None = None, duplicate_of: Server | None = None):
        super().__init__(parent)
        self.app = app
        self.ctx = app.ctx
        self.server = server
        self.saved: Server | None = None
        self._alias_touched = server is not None
        self._key_data: bytes | None = None
        self._key_name: str | None = server.key_filename if server else None
        self.tunnels: list[Tunnel] = list(self.ctx.vault.list_tunnels(server.id)) if server else []
        self.deleted_tunnels: list[int] = []
        self.setWindowTitle(f"Edit {server.name}" if server else "Add server")
        self.resize(640, 720)
        secrets = self.ctx.vault.get_secrets(server.id) if server else ServerSecrets()
        self._orig_secret = secrets.secret

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(24, 20, 24, 12)
        lay.setSpacing(14)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        g = self.ctx.settings
        s = server or Server(alias="", name="", host="", port=g.default_port, username=g.default_username)
        # ---------------- basics
        form = QFormLayout()
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self.name = QLineEdit(s.name)
        self.name.setPlaceholderText("e.g. Production API")
        self.alias = QLineEdit(s.alias)
        self.alias.setPlaceholderText("one word, e.g. webserver")
        self.alias_hint = label("Also used as the terminal command when command-line integration is on.", "muted")
        self.host = QLineEdit(s.host)
        self.host.setPlaceholderText("host name or IP address")
        self.port = QSpinBox(); self.port.setRange(1, 65535); self.port.setValue(s.port)
        self.user = QLineEdit(s.username)
        self.user.setPlaceholderText("root, ubuntu, ec2-user…")
        hp = QHBoxLayout(); hp.addWidget(self.host, 1); hp.addWidget(QLabel("Port")); hp.addWidget(self.port)
        form.addRow("Name", self.name)
        form.addRow("Command", self.alias)
        form.addRow("", self.alias_hint)
        form.addRow("Host", hp)
        form.addRow("Username", self.user)
        lay.addLayout(form)
        self.name.textChanged.connect(self._name_changed)
        self.alias.textEdited.connect(lambda *_: setattr(self, "_alias_touched", True))
        self.alias.textChanged.connect(self._validate_alias)

        # ---------------- sign-in
        lay.addWidget(label("Sign-in", "section"))
        self.auth_group = QButtonGroup(self)
        ar = QHBoxLayout()
        for i, (k, text) in enumerate(((AUTH_PASSWORD, "Password"), (AUTH_KEY, "Private key"),
                                       (AUTH_AGENT, "SSH agent"), (AUTH_INTERACTIVE, "Ask every time"))):
            rb = QRadioButton(text)
            rb.setProperty("auth", k)
            self.auth_group.addButton(rb, i)
            ar.addWidget(rb)
            if k == s.auth_type:
                rb.setChecked(True)
        ar.addStretch()
        lay.addLayout(ar)
        self.pw = PasswordField("Server password")
        self.pw.before_reveal = self._confirm_reveal
        if s.auth_type == AUTH_PASSWORD and secrets.secret:
            self.pw.setText(secrets.secret.decode("utf-8", "replace"))
        self.key_zone = KeyDropZone()
        self.key_zone.loaded.connect(self._key_loaded)
        self.passphrase = PasswordField("Key passphrase (only if the key has one)")
        self.passphrase.before_reveal = self._confirm_reveal
        self.passphrase.setText(secrets.key_passphrase)
        self.auth_note = label("", "muted", wrap=True)
        lay.addWidget(self.pw)
        lay.addWidget(self.key_zone)
        lay.addWidget(self.passphrase)
        lay.addWidget(self.auth_note)
        if s.auth_type == AUTH_KEY and secrets.secret:
            self._key_data = secrets.secret
            self._describe_key()
        self.auth_group.buttonToggled.connect(lambda *_: self._auth_changed())

        # ---------------- details
        det = QWidget(); df = QFormLayout(det); df.setVerticalSpacing(10); df.setContentsMargins(0, 0, 0, 0)
        self.env = QComboBox(); self.env.setEditable(True)
        envs = sorted({x.environment for x in self.ctx.vault.list_servers() if x.environment} |
                      {"production", "staging", "development"}, key=str.lower)
        self.env.addItem("")
        self.env.addItems(envs)
        self.env.setCurrentText(s.environment)
        self.tags = QLineEdit(", ".join(s.tags)); self.tags.setPlaceholderText("comma separated, e.g. aws, web")
        self.desc = QLineEdit(s.description)
        self.color = QComboBox()
        for c in TAG_COLORS:
            self.color.addItem(THEME.icon("star_fill", c) if c else THEME.icon("cancel", THEME.c("muted")),
                               c or "No colour", c)
        self.color.setCurrentIndex(max(0, TAG_COLORS.index(s.color) if s.color in TAG_COLORS else 0))
        self.fav = QCheckBox("Show in Favorites"); self.fav.setChecked(s.favorite)
        self.notes = QPlainTextEdit(secrets.notes); self.notes.setPlaceholderText("Encrypted notes")
        self.notes.setFixedHeight(80)
        df.addRow("Environment", self.env)
        df.addRow("Tags", self.tags)
        df.addRow("Description", self.desc)
        df.addRow("Colour", self.color)
        df.addRow("", self.fav)
        df.addRow("Notes", self.notes)
        lay.addWidget(Collapsible("Details", det, expanded=server is None or bool(s.environment or s.tags)))

        # ---------------- connection
        o = s.options
        con = QWidget(); cf = QFormLayout(con); cf.setVerticalSpacing(10); cf.setContentsMargins(0, 0, 0, 0)
        self.timeout = _opt_spin(1, 300, f"Default ({g.connect_timeout} s)", " s")
        self.keepalive = _opt_spin(0, 3600, f"Default ({g.keepalive} s)", " s")
        self.retries = _opt_spin(0, 10, f"Default ({g.retries})")
        for sp, v in ((self.timeout, o.connect_timeout), (self.keepalive, o.keepalive), (self.retries, o.retries)):
            if v is not None:
                sp.setValue(v)
        self.jump = QComboBox()
        self.jump.addItem("None (connect directly)", "")
        for x in self.ctx.vault.list_servers():
            if not server or x.id != server.id:
                self.jump.addItem(f"{x.name} ({x.alias})", x.alias)
        self.jump.setCurrentIndex(max(0, self.jump.findData(o.jump_alias)))
        self.hk = QComboBox()
        self.hk.addItem("Ask to confirm new servers, block changed keys", "confirm")
        self.hk.addItem("Strict: only connect if the key is already trusted", "strict")
        self.hk.setCurrentIndex(0 if o.host_key_policy != "strict" else 1)
        self.session_limit = _opt_spin(1, 1440, "Use global limit", " min")
        if o.session_minutes is not None:
            self.session_limit.setValue(o.session_minutes)
        self.integrated_only = QCheckBox("Block external terminals and sv for this server")
        self.integrated_only.setChecked(o.integrated_only)
        cf.addRow("Timeout", self.timeout)
        cf.addRow("Keepalive", self.keepalive)
        cf.addRow("Retries", self.retries)
        cf.addRow("Jump host", self.jump)
        cf.addRow("Host key", self.hk)
        cf.addRow("Integrated session limit", self.session_limit)
        cf.addRow("", self.integrated_only)
        cf.addRow(label("The shortest global, server or jump host limit applies to new integrated connections. "
                        "External terminals cannot enforce a time limit.", "muted", wrap=True))
        lay.addWidget(Collapsible("Connection", con, expanded=bool(o.jump_alias or o.integrated_only or o.session_minutes)))

        # ---------------- session
        ses = QWidget(); sf = QFormLayout(ses); sf.setVerticalSpacing(10); sf.setContentsMargins(0, 0, 0, 0)
        self.method = QComboBox()
        self.method.addItem(f"Default ({'integrated terminal' if g.connection_method == 'integrated' else 'external terminal'})", None)
        self.method.addItem("Integrated terminal", "integrated")
        self.method.addItem("External terminal", "external")
        self.method.setCurrentIndex(max(0, self.method.findData(o.connection_method)))
        def update_method(restricted):
            if restricted:
                self.method.setCurrentIndex(self.method.findData("integrated"))
            self.method.setEnabled(not restricted)

        update_method(o.integrated_only)
        self.integrated_only.toggled.connect(update_method)
        self.term = QComboBox()
        self.term.addItem(f"Default ({TERMINALS[g.external_terminal]})", None)
        for k, v in TERMINALS.items():
            self.term.addItem(v, k)
        self.term.setCurrentIndex(max(0, self.term.findData(o.external_terminal)))
        self.font_size = _opt_spin(6, 48, f"Default ({g.terminal_font_size} pt)", " pt")
        if o.terminal_font_size:
            self.font_size.setValue(o.terminal_font_size)
        self.remote_dir = QLineEdit(o.remote_dir); self.remote_dir.setPlaceholderText("e.g. /var/www")
        self.post = QPlainTextEdit(secrets.post_login); self.post.setPlaceholderText("One command per line (encrypted)")
        self.post.setFixedHeight(70)
        self.envvars = QPlainTextEdit("\n".join(f"{k}={v}" for k, v in secrets.env.items()))
        self.envvars.setPlaceholderText("NAME=value per line (encrypted; the server must accept them)")
        self.envvars.setFixedHeight(70)
        sf.addRow("Open in", self.method)
        sf.addRow("External terminal", self.term)
        sf.addRow("Font size", self.font_size)
        sf.addRow("Start in folder", self.remote_dir)
        sf.addRow("After login run", self.post)
        sf.addRow("Environment", self.envvars)
        lay.addWidget(Collapsible("Terminal and session", ses,
                                  expanded=bool(o.remote_dir or secrets.post_login or secrets.env)))

        # ---------------- tunnels
        tw = QWidget(); tl = QVBoxLayout(tw); tl.setContentsMargins(0, 0, 0, 0)
        self.tun_list = QListWidget()
        self.tun_list.setFixedHeight(96)
        self.tun_list.itemDoubleClicked.connect(lambda *_: self._edit_tunnel())
        tb = QHBoxLayout()
        tb.addWidget(button("Add forward", "add", slot=self._add_tunnel))
        tb.addWidget(button("Edit", "edit", slot=self._edit_tunnel))
        tb.addWidget(button("Remove", "delete", slot=self._remove_tunnel))
        tb.addStretch()
        tl.addWidget(self.tun_list)
        tl.addLayout(tb)
        self._refresh_tunnels()
        lay.addWidget(Collapsible("Port forwarding", tw, expanded=bool(self.tunnels)))
        lay.addStretch()

        # ---------------- footer
        foot = QFrame()
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(24, 10, 24, 16)
        self.err = label("", "danger", wrap=True)
        fl.addWidget(self.err, 1)
        fl.addWidget(button("Cancel", slot=self.reject))
        self.save_btn = button("Save" if server else "Add server", kind="primary", slot=self.save)
        self.save_btn.setDefault(True)
        fl.addWidget(self.save_btn)
        outer.addWidget(foot)
        self._auth_changed()
        self._validate_alias()
        self.name.setFocus()

    # ------------------------------------------------------------ helpers
    def _auth(self) -> str:
        b = self.auth_group.checkedButton()
        return b.property("auth") if b else AUTH_PASSWORD

    def _auth_changed(self):
        a = self._auth()
        self.pw.setVisible(a == AUTH_PASSWORD)
        self.key_zone.setVisible(a == AUTH_KEY)
        self.passphrase.setVisible(a == AUTH_KEY)
        self.auth_note.setText({AUTH_AGENT: "Uses keys from the Windows OpenSSH Authentication Agent. Nothing is "
                                            "stored in the vault.",
                                AUTH_INTERACTIVE: "You will be asked for the password or code each time you connect. "
                                                  "Nothing is stored.",
                                AUTH_KEY: "The key is copied into the vault and encrypted. You can move or delete the "
                                          "original file afterwards."}.get(a, ""))
        self.auth_note.setVisible(bool(self.auth_note.text()))

    def _name_changed(self, t: str):
        if not self._alias_touched:
            self.alias.setText(slug_alias(t) if t.strip() else "")

    def _validate_alias(self) -> bool:
        a = self.alias.text().strip()
        msg = ""
        try:
            validate_alias(a)
            if self.ctx.vault.alias_taken(a, self.server.id if self.server else None):
                msg = f"'{a}' is already used by another server."
        except ValidationError as e:
            msg = str(e) if a else ""
        self.alias.setProperty("invalid", bool(msg))
        self.alias.style().polish(self.alias)
        self.alias_hint.setText(msg or "Also used as the terminal command when command-line integration is on.")
        self.alias_hint.setProperty("role", "danger" if msg else "muted")
        self.alias_hint.style().polish(self.alias_hint)
        return not msg

    def _confirm_reveal(self) -> bool:
        if not self.ctx.settings.reveal_needs_master:
            return True
        return self.app.confirm_master(self, "Enter your master password to show this secret.")

    def _key_loaded(self, data: bytes, name: str):
        self._key_data, self._key_name = data, name
        self._describe_key()

    def _describe_key(self):
        from ..ssh.client import key_needs_passphrase
        needs = key_needs_passphrase(self._key_data)
        self.key_zone.set_status(f"<b>{self._key_name or 'Stored key'}</b> — "
                                 + ("protected with a passphrase" if needs else "no passphrase")
                                 + ". Drop or choose another file to replace it.")

    def _refresh_tunnels(self):
        self.tun_list.clear()
        for t in self.tunnels:
            it = QListWidgetItem(THEME.icon("tunnel"), f"{t.name}   ·   {t.describe()}" + ("   ·   auto" if t.auto_start else ""))
            self.tun_list.addItem(it)

    def _add_tunnel(self):
        d = TunnelEditor(self, Tunnel(server_id=self.server.id if self.server else 0))
        if d.exec():
            self.tunnels.append(d.result_tunnel)
            self._refresh_tunnels()

    def _edit_tunnel(self):
        i = self.tun_list.currentRow()
        if i < 0:
            return
        d = TunnelEditor(self, self.tunnels[i])
        if d.exec():
            self.tunnels[i] = d.result_tunnel
            self._refresh_tunnels()

    def _remove_tunnel(self):
        i = self.tun_list.currentRow()
        if i >= 0:
            t = self.tunnels.pop(i)
            if t.id:
                self.deleted_tunnels.append(t.id)
            self._refresh_tunnels()

    # --------------------------------------------------------------- save
    def save(self):
        if not self._validate_alias():
            self.err.setText("Fix the command name first.")
            self.alias.setFocus()
            return
        auth = self._auth()
        env = {}
        for line in self.envvars.toPlainText().splitlines():
            if line.strip():
                if "=" not in line:
                    self.err.setText(f"Environment line '{line.strip()}' must look like NAME=value.")
                    return
                k, v = line.split("=", 1)
                env[k.strip()] = v
        secret = b""
        if auth == AUTH_PASSWORD:
            secret = self.pw.text().encode("utf-8")
        elif auth == AUTH_KEY:
            secret = self._key_data or b""
        opts = ServerOptions(connect_timeout=_spin_val(self.timeout), keepalive=_spin_val(self.keepalive),
                             retries=_spin_val(self.retries), connection_method=self.method.currentData(),
                             external_terminal=self.term.currentData(), remote_dir=self.remote_dir.text().strip(),
                             jump_alias=self.jump.currentData() or "", host_key_policy=self.hk.currentData(),
                             integrated_only=self.integrated_only.isChecked(), session_minutes=_spin_val(self.session_limit),
                             terminal_font_size=_spin_val(self.font_size))
        s = Server(id=self.server.id if self.server else None, alias=self.alias.text().strip(),
                   name=self.name.text().strip(), host=self.host.text().strip(), port=self.port.value(),
                   username=self.user.text().strip(), auth_type=auth, description=self.desc.text().strip(),
                   environment=self.env.currentText().strip(),
                   tags=[t for t in self.tags.text().split(",") if t.strip()], color=self.color.currentData() or "",
                   favorite=self.fav.isChecked(), options=opts, key_filename=self._key_name if auth == AUTH_KEY else None)
        sec = ServerSecrets(secret=secret, key_passphrase=self.passphrase.text() if auth == AUTH_KEY else "",
                            notes=self.notes.toPlainText(), post_login=self.post.toPlainText(), env=env)
        from ..ssh.client import key_needs_passphrase
        if auth == AUTH_KEY and secret and key_needs_passphrase(secret) and sec.key_passphrase:
            from ..ssh.client import load_private_key
            try:
                load_private_key(secret, sec.key_passphrase)
            except Exception:
                self.err.setText("The key passphrase is not correct.")
                return
        try:
            v = self.ctx.vault
            self.saved = v.update_server(s, sec) if self.server else v.add_server(s, sec)
            for tid in self.deleted_tunnels:
                v.delete_tunnel(tid)
            for t in self.tunnels:
                t.server_id = self.saved.id
                v.save_tunnel(t)
        except ValidationError as e:
            self.err.setText(str(e))
            return
        except Exception as e:  # noqa: BLE001
            self.err.setText(f"Could not save: {e}")
            return
        self.ctx.log.add("server_updated" if self.server else "server_added", self.saved.alias)
        self.accept()
