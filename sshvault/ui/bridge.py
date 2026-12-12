"""Run UI prompts from worker threads (host key confirmation, passphrases, keyboard-interactive)."""
from __future__ import annotations

import html
import re
import threading

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QInputDialog, QLabel, QLineEdit,
                               QMessageBox, QVBoxLayout)

from ..core.models import Server

# C0/C1 controls and bidirectional overrides: server-chosen text must not reorder or hide what the user reads.
_UNSAFE_CHARS = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def _h(text) -> str:
    """Escape for the rich-text dialogs: names come from imports, so they must not inject markup."""
    return html.escape(_UNSAFE_CHARS.sub("", str(text)))


def plain(text: str) -> str:
    return _UNSAFE_CHARS.sub("", text or "")


class UiBridge(QObject):
    _call = Signal(object)

    def __init__(self):
        super().__init__()
        self._call.connect(self._run)

    @Slot(object)
    def _run(self, job):
        fn, box, evt = job
        try:
            box["r"] = fn()
        except BaseException as e:  # noqa: BLE001
            box["e"] = e
        finally:
            evt.set()

    def call(self, fn):
        """Run fn on the UI thread and return its result (blocks the calling worker)."""
        if QThread.currentThread() is self.thread():
            return fn()
        box, evt = {}, threading.Event()
        self._call.emit((fn, box, evt))
        evt.wait()
        if "e" in box:
            raise box["e"]
        return box.get("r")


class GuiPrompter:
    def __init__(self, bridge: UiBridge, parent_fn):
        self.bridge = bridge
        self.parent_fn = parent_fn

    def confirm_host_key(self, server: Server, key_type: str, fp: str) -> bool:
        def ask():
            box = QMessageBox(self.parent_fn())
            box.setWindowTitle("Verify new server")
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(f"<b>First connection to {_h(server.name)}</b><br>{_h(server.host)}:{int(server.port)}")
            box.setInformativeText(
                f"Check that this fingerprint matches the one your server shows or your administrator gave you:"
                f"<br><br><code>{_h(key_type)}<br>{_h(fp)}</code><br><br>Trust this server and connect?")
            trust = box.addButton("Trust and connect", QMessageBox.ButtonRole.AcceptRole)
            cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(cancel)            # Enter must not trust a new server by accident
            box.exec()
            return box.clickedButton() is trust
        return bool(self.bridge.call(ask))

    def host_key_changed(self, server: Server, key_type: str, new_fp: str, old: list[str]) -> bool:
        def ask():
            d = QDialog(self.parent_fn())
            d.setWindowTitle("Server identity changed")
            lay = QVBoxLayout(d)
            t = QLabel(f"<b>Warning: the host key of {_h(server.name)} ({_h(server.host)}:{int(server.port)}) "
                       "has changed.</b>")
            t.setWordWrap(True)
            lay.addWidget(t)
            body = QLabel(
                "This happens when the server was reinstalled or its keys were replaced — or when someone is "
                "intercepting the connection. The connection was blocked.<br><br>"
                f"Trusted before:<br><code>{'<br>'.join(_h(o) for o in old)}</code><br><br>"
                f"Presented now:<br><code>{_h(key_type)}  {_h(new_fp)}</code>")
            body.setWordWrap(True)
            body.setTextInteractionFlags(body.textInteractionFlags() | body.textInteractionFlags().TextSelectableByMouse)
            lay.addWidget(body)
            chk = QCheckBox("I confirmed the new fingerprint with the server's administrator")
            lay.addWidget(chk)
            bb = QDialogButtonBox()
            replace = bb.addButton("Replace trusted key and connect", QDialogButtonBox.ButtonRole.DestructiveRole)
            cancel = bb.addButton("Don't connect", QDialogButtonBox.ButtonRole.RejectRole)
            replace.setEnabled(False)
            chk.toggled.connect(replace.setEnabled)
            replace.clicked.connect(d.accept)
            cancel.clicked.connect(d.reject)
            cancel.setDefault(True)
            lay.addWidget(bb)
            return d.exec() == QDialog.DialogCode.Accepted
        return bool(self.bridge.call(ask))

    def ask_secret(self, title: str, prompt: str, echo: bool = False) -> str | None:
        def ask():
            # title and prompt may come from the server (keyboard-interactive): shown as plain text only, so a
            # server cannot draw a convincing fake "SSH Vault" dialog with markup
            d = QInputDialog(self.parent_fn())
            d.setWindowTitle(plain(title)[:120])
            d.setLabelText(plain(prompt)[:2000])
            for lbl in d.findChildren(QLabel):
                lbl.setTextFormat(Qt.TextFormat.PlainText)
            d.setTextEchoMode(QLineEdit.EchoMode.Normal if echo else QLineEdit.EchoMode.Password)
            ok = d.exec() == QDialog.DialogCode.Accepted
            text = d.textValue()
            d.deleteLater()
            return text if ok else None
        return self.bridge.call(ask)
