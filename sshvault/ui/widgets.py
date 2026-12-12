"""Small reusable widgets."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from .theme import THEME


def label(text: str = "", role: str | None = None, wrap: bool = False) -> QLabel:
    lb = QLabel(text)
    if role:
        lb.setProperty("role", role)
    lb.setWordWrap(wrap)
    if wrap:
        lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lb


def button(text: str, icon: str | None = None, kind: str | None = None, tip: str | None = None,
           slot=None) -> QPushButton:
    b = QPushButton(text)
    if icon:
        col = THEME.on_accent() if kind == "primary" else (THEME.c("danger") if kind == "danger" else None)
        b.setIcon(THEME.icon(icon, col))
    if kind:
        b.setProperty("kind", kind)
    if tip:
        b.setToolTip(tip)
    if slot:
        b.clicked.connect(slot)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def tool(icon: str, tip: str, slot=None, checkable: bool = False) -> QToolButton:
    b = QToolButton()
    b.setIcon(THEME.icon(icon))
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.setCheckable(checkable)
    b.setAutoRaise(True)
    if slot:
        b.clicked.connect(slot)
    return b


def hline() -> QFrame:
    f = QFrame()
    f.setProperty("role", "hline")
    return f


class Card(QFrame):
    def __init__(self, parent=None, pad: int = 16):
        super().__init__(parent)
        self.setProperty("role", "card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(pad, pad, pad, pad)
        self.lay.setSpacing(8)


class SearchField(QLineEdit):
    def __init__(self, placeholder: str = "Search", parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)
        self.addAction(THEME.icon("search", THEME.c("muted")), QLineEdit.ActionPosition.LeadingPosition)
        self.setAccessibleName(placeholder)


class PasswordField(QWidget):
    """Masked line edit with an explicit show/hide control."""
    textChanged = Signal(str)

    def __init__(self, placeholder: str = "", parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setPlaceholderText(placeholder)
        self.edit.textChanged.connect(self.textChanged)
        self.eye = tool("eye", "Show password", self._toggle, checkable=True)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.eye)
        self.before_reveal = None     # optional callable -> bool (e.g. ask master password)

    def _toggle(self, on: bool):
        if on and self.before_reveal and not self.before_reveal():
            self.eye.setChecked(False)
            return
        self.edit.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
        self.eye.setIcon(THEME.icon("eye_off" if on else "eye"))
        self.eye.setToolTip("Hide password" if on else "Show password")

    def text(self) -> str:
        return self.edit.text()

    def setText(self, t: str):
        self.edit.setText(t)

    def setPlaceholderText(self, t: str):
        self.edit.setPlaceholderText(t)

    def setFocus(self):
        self.edit.setFocus()


class Collapsible(QWidget):
    def __init__(self, title: str, content: QWidget, expanded: bool = False, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.head = QToolButton()
        self.head.setText(title)
        self.head.setCheckable(True)
        self.head.setChecked(expanded)
        self.head.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.head.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.head.setStyleSheet("QToolButton { font-weight: 600; text-align: left; }")
        self.head.toggled.connect(self._set)
        self.content = content
        lay.addWidget(self.head)
        lay.addWidget(content)
        self._set(expanded)

    def _set(self, on: bool):
        self.head.setIcon(THEME.icon("chev_down" if on else "chev_right", size=12))
        self.content.setVisible(on)


class EmptyState(QWidget):
    def __init__(self, icon: str, title: str, text: str, action_text: str | None = None, slot=None, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(THEME.icon(icon, THEME.c("muted"), 40).pixmap(40, 40))
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        t = label(title, "section")
        t.setAlignment(Qt.AlignmentFlag.AlignCenter)
        d = label(text, "muted", wrap=True)
        d.setAlignment(Qt.AlignmentFlag.AlignCenter)
        d.setMaximumWidth(420)
        lay.addWidget(ic)
        lay.addWidget(t)
        lay.addWidget(d, 0, Qt.AlignmentFlag.AlignHCenter)
        if action_text:
            b = button(action_text, "add", "primary", slot=slot)
            lay.addSpacing(6)
            lay.addWidget(b, 0, Qt.AlignmentFlag.AlignHCenter)


class Toast(QFrame):
    """Transient, non-blocking feedback at the bottom of the window."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setProperty("role", "card")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        self.icon = QLabel()
        self.text = QLabel()
        self.text.setWordWrap(True)
        lay.addWidget(self.icon)
        lay.addWidget(self.text, 1)
        self.hide()
        self._timer = QTimer(self, singleShot=True, timeout=self.hide)
        self._eff = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._eff)
        self._anim = QPropertyAnimation(self._eff, b"opacity", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def show_message(self, text: str, kind: str = "info", ms: int = 3500):
        icon = {"error": "warning", "warning": "warning", "success": "check"}.get(kind, "info")
        col = {"error": THEME.c("danger"), "warning": THEME.c("warning"), "success": THEME.c("success")}.get(kind)
        self.icon.setPixmap(THEME.icon(icon, col, 16).pixmap(16, 16))
        self.text.setText(text)
        self.setMaximumWidth(min(560, self.parent().width() - 40))
        self.adjustSize()
        self.reposition()
        self.raise_()
        self.show()
        if THEME.animations:
            self._anim.stop()
            self._anim.setStartValue(0.0)
            self._anim.setEndValue(1.0)
            self._anim.start()
        else:
            self._eff.setOpacity(1.0)
        self._timer.start(ms if kind != "error" else max(ms, 7000))

    def reposition(self):
        p = self.parent()
        self.move((p.width() - self.width()) // 2, p.height() - self.height() - 24)


class StatusDot(QLabel):
    COLORS = {"up": "success", "down": "danger", "busy": "warning", "idle": "muted"}

    def __init__(self, state: str = "idle", parent=None):
        super().__init__(parent)
        self.set_state(state)

    def set_state(self, state: str, tip: str = ""):
        col = THEME.c(self.COLORS.get(state, "muted"))
        self.setFixedSize(10, 10)
        self.setStyleSheet(f"background:{col}; border-radius:5px;")
        self.setToolTip(tip or state)
        self.setAccessibleName(tip or state)


def file_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def short_path(p: str | Path, n: int = 48) -> str:
    s = str(p)
    return s if len(s) <= n else "…" + s[-(n - 1):]


def make_action(parent, text: str, icon: str | None = None, slot=None, shortcut: str | None = None) -> QAction:
    a = QAction(text, parent)
    if icon:
        a.setIcon(THEME.icon(icon))
    if slot:
        a.triggered.connect(slot)
    if shortcut:
        a.setShortcut(shortcut)
    return a
