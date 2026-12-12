"""Integrated terminal: pyte (VT100/xterm emulation) rendered by a Qt widget.

Supports ANSI 16/256/true colour, bold/italic/underline/reverse, Unicode (wide characters), alternate screen
(vim, htop, less, tmux), application cursor keys, bracketed paste, scrollback, mouse selection, copy/paste,
resize -> PTY window-change, and Ctrl/Alt key sequences.
"""
from __future__ import annotations

import re
from collections import deque

import pyte
from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QKeyEvent, QPainter
from PySide6.QtWidgets import QApplication, QMenu, QWidget

ALT_MODES = {47, 1047, 1049}
DECCKM = 1 << 5          # pyte stores private modes shifted left by 5
BRACKETED_PASTE = 2004 << 5

PALETTES = {
    "vault-dark": ("#1b1b1b", "#e0e0e0", ["#2e2e2e", "#f0605f", "#7ccf6f", "#e5c07b", "#61afef", "#c678dd", "#56b6c2",
                                          "#d0d0d0", "#6b6b6b", "#ff7b7a", "#98e08a", "#f0d48f", "#82c4ff", "#d79bf0",
                                          "#74d2de", "#ffffff"]),
    "vault-light": ("#fbfbfb", "#1f1f1f", ["#1f1f1f", "#c4314b", "#1a7f37", "#8a6100", "#0b5cad", "#8b3fae", "#0e7c86",
                                           "#6e6e6e", "#5c5c5c", "#d9354f", "#22963f", "#a37200", "#1f6fd1", "#a24fc4",
                                           "#13929e", "#9a9a9a"]),
    "campbell": ("#0c0c0c", "#cccccc", ["#0c0c0c", "#c50f1f", "#13a10e", "#c19c00", "#0037da", "#881798", "#3a96dd",
                                        "#cccccc", "#767676", "#e74856", "#16c60c", "#f9f1a5", "#3b78ff", "#b4009e",
                                        "#61d6d6", "#f2f2f2"]),
    "solarized-dark": ("#002b36", "#93a1a1", ["#073642", "#dc322f", "#859900", "#b58900", "#268bd2", "#d33682",
                                              "#2aa198", "#eee8d5", "#586e75", "#cb4b16", "#586e75", "#657b83",
                                              "#839496", "#6c71c4", "#93a1a1", "#fdf6e3"]),
}
NAMES = ["black", "red", "green", "brown", "blue", "magenta", "cyan", "white"]


_ATTR_CACHE: dict = {}


def _attrs(c) -> tuple:
    key = (c.fg, c.bg, c.bold, c.italics, c.underscore, c.reverse, c.strikethrough)
    return _ATTR_CACHE.setdefault(key, key)          # one shared tuple per distinct style


DEFAULT_ATTRS = ("default", "default", False, False, False, False, False)


def line_runs(line, cols: int, strip: bool = False) -> tuple:
    """A pyte line (dict of Char per column) as ((cells, text, attrs), ...) runs of equal style.

    With strip=True trailing default-style blanks are dropped (used for scrollback, where they carry nothing).
    """
    runs = []
    x = 0
    while x < cols:
        a = _attrs(line[x])
        start = x
        text = []
        while x < cols:
            c = line[x]
            if c.fg != a[0] or c.bg != a[1] or c.bold != a[2] or c.italics != a[3] or c.underscore != a[4] \
                    or c.reverse != a[5] or c.strikethrough != a[6]:
                break
            text.append(c.data)
            x += 1
        runs.append((x - start, "".join(text), a))
    if strip:
        while runs and runs[-1][2] == DEFAULT_ATTRS and not runs[-1][1].strip():
            runs.pop()
        if runs and runs[-1][2] == DEFAULT_ATTRS:
            cells, text, a = runs[-1]
            t = text.rstrip(" ")
            runs[-1] = (cells - (len(text) - len(t)), t, a)
    return tuple(runs)


class History:
    """Bounded scrollback of compact lines: a few hundred bytes per line instead of a dict of cells (~17 KB)."""

    def __init__(self, maxlen: int):
        self.top: deque = deque(maxlen=max(0, maxlen))

    def clear(self):
        self.top.clear()


_PASTE_UNSAFE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


class VaultScreen(pyte.Screen):
    """pyte Screen + compact bounded scrollback + alternate screen buffer + title callback."""

    def __init__(self, cols, rows, history):
        self.history = History(history)
        self._alt = None
        super().__init__(cols, rows)
        self.on_title = lambda t: None
        self.on_bell = lambda: None

    def set_title(self, param):
        super().set_title(param)
        self.on_title(param)

    def bell(self, *a):
        self.on_bell()

    def reset(self):
        super().reset()
        self.history.clear()
        self._alt = None

    def erase_in_display(self, how=0, *args, **kwargs):
        if how == 3:                    # "clear" sends ESC[3J: drop the scrollback too
            self.history.clear()
            how = 2
        super().erase_in_display(how, *args, **kwargs)

    def _copy_buffer(self):
        out = {}
        for y, line in self.buffer.items():
            c = type(line)(self.default_char)
            c.update(line)
            out[y] = c
        return out

    def set_mode(self, *modes, **kw):
        if kw.get("private") and ALT_MODES.intersection(modes) and self._alt is None:
            self._alt = (self._copy_buffer(), self.cursor.x, self.cursor.y)
            self.erase_in_display(2)
        super().set_mode(*modes, **kw)

    def reset_mode(self, *modes, **kw):
        super().reset_mode(*modes, **kw)
        if kw.get("private") and ALT_MODES.intersection(modes) and self._alt is not None:
            saved, x, y = self._alt
            self._alt = None
            self.buffer.clear()
            self.buffer.update(saved)
            self.cursor.x, self.cursor.y = min(x, self.columns - 1), min(y, self.lines - 1)
            self.dirty.update(range(self.lines))

    def index(self):
        # A line leaving the top of the full screen becomes scrollback (not from full-screen apps or scroll regions).
        top, bottom = self.margins or (0, self.lines - 1)
        if self.cursor.y == bottom and top == 0 and self._alt is None and self.history.top.maxlen:
            self.history.top.append(line_runs(self.buffer[0], self.columns, strip=True))
        super().index()


class TerminalWidget(QWidget):
    send = Signal(bytes)
    resized = Signal(int, int)        # cols, rows
    title_changed = Signal(str)

    def __init__(self, font_family="Cascadia Mono", font_size=11, theme="vault-dark", scrollback=5000, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_InputMethodEnabled)
        self.setAccessibleName("Terminal")
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.screen = VaultScreen(80, 24, scrollback)
        self.screen.write_process_input = lambda data: self.send.emit(data.encode("utf-8"))
        self.screen.on_title = lambda t: self.title_changed.emit(t)
        self.stream = pyte.ByteStream(self.screen)
        self.offset = 0                        # lines scrolled back
        self.sel_a: tuple[int, int] | None = None
        self.sel_b: tuple[int, int] | None = None
        self.read_only = False
        self._cursor_on = True
        self._dirty = False
        self._paint_timer = QTimer(self, singleShot=True, interval=12, timeout=self.update)
        self._blink = QTimer(self, interval=600, timeout=self._toggle_cursor)   # only while focused
        self.set_theme(theme)
        self.set_font(font_family, font_size)

    # ------------------------------------------------------------ config
    def set_font(self, family: str, size: int):
        f = QFont(family)
        f.setStyleHint(QFont.StyleHint.Monospace)
        f.setFixedPitch(True)
        f.setPointSize(size)
        if not QFontMetricsF(f).horizontalAdvance("M") or f.family().lower() not in family.lower():
            for alt in ("Cascadia Mono", "Consolas", "Courier New"):
                f.setFamily(alt)
                if QFontMetricsF(f).horizontalAdvance("M"):
                    break
        self.tfont = f
        self.bfont = QFont(f)
        self.bfont.setBold(True)
        fm = QFontMetricsF(f)
        self.cw = fm.horizontalAdvance("M")
        self.ch = fm.height()
        self.ascent = fm.ascent()
        self._fit()
        self.update()

    def set_theme(self, name: str):
        bg, fg, ansi = PALETTES.get(name, PALETTES["vault-dark"])
        self.bg, self.fg = QColor(bg), QColor(fg)
        self.ansi = [QColor(c) for c in ansi]
        self.update()

    # -------------------------------------------------------------- data
    def feed(self, data: bytes):
        self.stream.feed(data)
        if self.offset:
            self.offset = 0
        self.sel_a = self.sel_b = None
        self._cursor_on = True
        self.paint_later()

    def reset(self):
        self.screen.reset()
        self.offset = 0
        self.update()

    def clear_scrollback(self):
        self.screen.history.clear()
        self.offset = 0
        self.update()

    # ------------------------------------------------------------ layout
    def _fit(self):
        cols = max(20, int(self.width() / self.cw)) if self.width() > 0 else 80
        rows = max(5, int(self.height() / self.ch)) if self.height() > 0 else 24
        if (cols, rows) != (self.screen.columns, self.screen.lines):
            self.screen.resize(rows, cols)
            self.screen.dirty.update(range(rows))
            self.resized.emit(cols, rows)

    def resizeEvent(self, e):
        self._fit()
        super().resizeEvent(e)

    def size_cells(self) -> tuple[int, int]:
        return self.screen.columns, self.screen.lines

    # ----------------------------------------------------------- drawing
    def _color(self, name: str, fg: bool, bold: bool) -> QColor:
        if name == "default":
            return self.fg if fg else self.bg
        if name.startswith("bright"):
            base = name[6:]
            if base in NAMES:
                return self.ansi[8 + NAMES.index(base)]
        if name in NAMES:
            return self.ansi[NAMES.index(name) + (8 if (bold and fg) else 0)]
        if len(name) == 6:
            try:
                return QColor("#" + name)
            except Exception:
                pass
        return self.fg if fg else self.bg

    def _row_runs(self, abs_row: int) -> tuple:
        top = self.screen.history.top
        if abs_row < len(top):
            return top[abs_row]
        return line_runs(self.screen.buffer[abs_row - len(top)], self.screen.columns)

    def _visible_lines(self):
        start = len(self.screen.history.top) - self.offset
        return [self._row_runs(start + r) for r in range(self.screen.lines)]

    def _abs_row(self, view_row: int) -> int:
        return len(self.screen.history.top) - self.offset + view_row

    def _selected(self, abs_row: int, col: int) -> bool:
        if self.sel_a is None or self.sel_b is None:
            return False
        a, b = sorted([self.sel_a, self.sel_b])
        return a <= (abs_row, col) <= b

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), self.bg)
        cols = self.screen.columns
        lines = self._visible_lines()
        sel_bg = QColor(self.fg)
        sel_bg.setAlpha(90)
        for row, runs in enumerate(lines):
            y = row * self.ch
            abs_row = self._abs_row(row)
            x = 0
            for cells, text, a in runs:
                start, x = x, x + cells
                c_fg, c_bg, bold, italics, underscore, reverse, strike = a
                fg = self._color(c_fg, True, bold)
                bg = self._color(c_bg, False, False)
                if reverse:
                    fg, bg = bg, fg
                rect = QRect(int(start * self.cw), int(y), int(cells * self.cw) + 1, int(self.ch) + 1)
                if bg != self.bg:
                    p.fillRect(rect, bg)
                s = text.rstrip() if bg == self.bg else text
                if s.strip():
                    f = self.bfont if bold else self.tfont
                    if italics or underscore or strike:
                        f = QFont(f)
                        f.setItalic(italics)
                        f.setUnderline(underscore)
                        f.setStrikeOut(strike)
                    p.setFont(f)
                    p.setPen(fg)
                    p.drawText(QPoint(int(start * self.cw), int(y + self.ascent)), s)
            if self.sel_a is not None:
                for sx in range(cols):
                    if self._selected(abs_row, sx):
                        p.fillRect(QRect(int(sx * self.cw), int(y), int(self.cw) + 1, int(self.ch)), sel_bg)
        # cursor
        cur = self.screen.cursor
        if self.offset == 0 and not cur.hidden and (self._cursor_on or not self.hasFocus()):
            r = QRect(int(cur.x * self.cw), int(cur.y * self.ch), int(self.cw), int(self.ch))
            col = QColor(self.fg)
            if self.hasFocus():
                col.setAlpha(170)
                p.fillRect(r, col)
            else:
                p.setPen(col)
                p.drawRect(r.adjusted(0, 0, -1, -1))
        if self.offset:
            p.setPen(self.fg)
            p.setFont(self.tfont)
            msg = f" ↑ {self.offset} lines (scroll down or type to return) "
            w = int(len(msg) * self.cw)
            p.fillRect(QRect(self.width() - w - 8, 4, w, int(self.ch)), self.ansi[8])
            p.drawText(QPoint(self.width() - w - 8, int(4 + self.ascent)), msg)
        p.end()
        self.screen.dirty.clear()

    def _toggle_cursor(self):
        if self.hasFocus():
            self._cursor_on = not self._cursor_on
            cur = self.screen.cursor
            self.update(QRect(int(cur.x * self.cw), int(cur.y * self.ch), int(self.cw) + 1, int(self.ch) + 1))

    # -------------------------------------------------------- selection
    def _cell_at(self, pos) -> tuple[int, int]:
        col = min(self.screen.columns - 1, max(0, int(pos.x() / self.cw)))
        row = min(self.screen.lines - 1, max(0, int(pos.y() / self.ch)))
        return self._abs_row(row), col

    def mousePressEvent(self, e):
        self.setFocus()
        if e.button() == Qt.MouseButton.LeftButton:
            self.sel_a = self._cell_at(e.position())
            self.sel_b = None
            self.update()
        elif e.button() == Qt.MouseButton.MiddleButton:
            self.paste(QGuiApplication.clipboard().text(QGuiApplication.clipboard().Mode.Selection) or
                       QGuiApplication.clipboard().text())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton and self.sel_a is not None:
            self.sel_b = self._cell_at(e.position())
            self.update()

    def mouseDoubleClickEvent(self, e):
        abs_row, col = self._cell_at(e.position())
        line = self._line_text(abs_row)
        lo = hi = col
        while lo > 0 and not line[lo - 1].isspace():
            lo -= 1
        while hi < len(line) - 1 and not line[hi + 1].isspace():
            hi += 1
        self.sel_a, self.sel_b = (abs_row, lo), (abs_row, hi)
        self.update()

    def _line_text(self, abs_row: int) -> str:
        t = "".join(text for _, text, _ in self._row_runs(abs_row))
        return t.ljust(self.screen.columns)

    def selected_text(self) -> str:
        if self.sel_a is None or self.sel_b is None:
            return ""
        (r1, c1), (r2, c2) = sorted([self.sel_a, self.sel_b])
        out = []
        for r in range(r1, r2 + 1):
            t = self._line_text(r)
            a = c1 if r == r1 else 0
            b = c2 + 1 if r == r2 else len(t)
            out.append(t[a:b].rstrip())
        return "\n".join(out)

    def copy(self) -> bool:
        t = self.selected_text()
        if t:
            QGuiApplication.clipboard().setText(t)
            return True
        return False

    def paste(self, text: str | None = None):
        text = QGuiApplication.clipboard().text() if text is None else text
        if not text or self.read_only:
            return
        # Clipboard text is untrusted (web pages can put anything there). Drop ESC and other control characters, so
        # it cannot end bracketed paste early ("\x1b[201~") or send key sequences; keep tab and line breaks.
        text = _PASTE_UNSAFE.sub("", text).replace("\r\n", "\r").replace("\n", "\r")
        bracketed = BRACKETED_PASTE in self.screen.mode
        lines = text.rstrip("\r").count("\r") + 1
        if not bracketed and lines > 1 and not self.confirm_multiline_paste(lines):
            return
        data = text.encode("utf-8")
        if bracketed:
            data = b"\x1b[200~" + data + b"\x1b[201~"
        self.send.emit(data)

    def confirm_multiline_paste(self, lines: int) -> bool:
        """Without bracketed paste the remote shell runs each pasted line as soon as it arrives."""
        from PySide6.QtWidgets import QMessageBox
        return QMessageBox.question(
            self, "Paste several lines", f"Paste {lines} lines? The remote shell may run each line as a command "
            "immediately.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes) == QMessageBox.StandardButton.Yes

    def select_all(self):
        self.sel_a = (0, 0)
        self.sel_b = (len(self.screen.history.top) + self.screen.lines - 1, self.screen.columns - 1)
        self.update()

    def contextMenuEvent(self, e):
        m = QMenu(self)
        a_copy = m.addAction("Copy", self.copy)
        a_copy.setShortcut("Ctrl+Shift+C")
        a_copy.setEnabled(bool(self.selected_text()))
        a_paste = m.addAction("Paste", self.paste)
        a_paste.setShortcut("Ctrl+Shift+V")
        m.addAction("Select all", self.select_all)
        m.addSeparator()
        m.addAction("Clear scrollback", self.clear_scrollback)
        m.exec(e.globalPos())

    def wheelEvent(self, e):
        steps = -int(e.angleDelta().y() / 40)
        self.offset = max(0, min(len(self.screen.history.top), self.offset - (-steps)))
        self.update()

    # ---------------------------------------------------------- keyboard
    def focusNextPrevChild(self, nxt):
        return False      # Tab belongs to the shell

    def focusInEvent(self, e):
        self._cursor_on = True
        self._blink.start()
        self.update()
        super().focusInEvent(e)

    def focusOutEvent(self, e):
        self._blink.stop()
        self._cursor_on = True
        self.update()
        super().focusOutEvent(e)

    def hideEvent(self, e):
        self._blink.stop()
        super().hideEvent(e)

    def paint_later(self):
        """Repaint soon, but only if visible: output for a hidden terminal just updates the screen model."""
        if self.isVisible() and not self._paint_timer.isActive():
            self._paint_timer.start()

    def keyPressEvent(self, e: QKeyEvent):
        if self.read_only:
            return
        mods = e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        key = e.key()
        if ctrl and shift and key == Qt.Key.Key_C:
            self.copy()
            return
        if (ctrl and shift and key == Qt.Key.Key_V) or (shift and key == Qt.Key.Key_Insert):
            self.paste()
            return
        if shift and key in (Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            step = self.screen.lines - 1
            self.offset = max(0, min(len(self.screen.history.top),
                                     self.offset + (step if key == Qt.Key.Key_PageUp else -step)))
            self.update()
            return
        data = self.key_bytes(e)
        if data:
            if self.offset:
                self.offset = 0
            self.send.emit(data)
            return
        super().keyPressEvent(e)

    def key_bytes(self, e: QKeyEvent) -> bytes:
        k = e.key()
        mods = e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        app_cursor = DECCKM in self.screen.mode
        arrows = {Qt.Key.Key_Up: "A", Qt.Key.Key_Down: "B", Qt.Key.Key_Right: "C", Qt.Key.Key_Left: "D",
                  Qt.Key.Key_Home: "H", Qt.Key.Key_End: "F"}
        if k in arrows:
            m = 1 + (1 if shift else 0) + (2 if alt else 0) + (4 if ctrl else 0)
            if m > 1:
                return f"\x1b[1;{m}{arrows[k]}".encode()
            return (("\x1bO" if app_cursor else "\x1b[") + arrows[k]).encode()
        special = {Qt.Key.Key_Return: b"\r", Qt.Key.Key_Enter: b"\r", Qt.Key.Key_Backspace: b"\x7f",
                   Qt.Key.Key_Tab: b"\t", Qt.Key.Key_Escape: b"\x1b", Qt.Key.Key_Insert: b"\x1b[2~",
                   Qt.Key.Key_Delete: b"\x1b[3~", Qt.Key.Key_PageUp: b"\x1b[5~", Qt.Key.Key_PageDown: b"\x1b[6~",
                   Qt.Key.Key_F1: b"\x1bOP", Qt.Key.Key_F2: b"\x1bOQ", Qt.Key.Key_F3: b"\x1bOR", Qt.Key.Key_F4: b"\x1bOS",
                   Qt.Key.Key_F5: b"\x1b[15~", Qt.Key.Key_F6: b"\x1b[17~", Qt.Key.Key_F7: b"\x1b[18~",
                   Qt.Key.Key_F8: b"\x1b[19~", Qt.Key.Key_F9: b"\x1b[20~", Qt.Key.Key_F10: b"\x1b[21~",
                   Qt.Key.Key_F11: b"\x1b[23~", Qt.Key.Key_F12: b"\x1b[24~"}
        if k == Qt.Key.Key_Backtab:
            return b"\x1b[Z"
        if k in special:
            out = special[k]
            if k == Qt.Key.Key_Backspace and ctrl:
                out = b"\x08"
            return (b"\x1b" + out) if alt and k in (Qt.Key.Key_Backspace, Qt.Key.Key_Return) else out
        if ctrl and not alt:
            if Qt.Key.Key_A <= k <= Qt.Key.Key_Z:
                return bytes([k - Qt.Key.Key_A + 1])
            ctrl_map = {Qt.Key.Key_Space: b"\x00", Qt.Key.Key_At: b"\x00", Qt.Key.Key_BracketLeft: b"\x1b",
                        Qt.Key.Key_Backslash: b"\x1c", Qt.Key.Key_BracketRight: b"\x1d",
                        Qt.Key.Key_AsciiCircum: b"\x1e", Qt.Key.Key_Underscore: b"\x1f", Qt.Key.Key_Minus: b"\x1f",
                        Qt.Key.Key_Slash: b"\x1f", Qt.Key.Key_Question: b"\x7f"}
            if k in ctrl_map:
                return ctrl_map[k]
        text = e.text()
        if text:
            b = text.encode("utf-8")
            return b"\x1b" + b if alt and not ctrl else b
        return b""

    def inputMethodEvent(self, e):
        if e.commitString():
            self.send.emit(e.commitString().encode("utf-8"))
        e.accept()

    def event(self, e):
        # Let Ctrl+Tab / Ctrl+PgUp etc. reach the window's shortcuts; keep plain Tab for the shell.
        if e.type() == e.Type.ShortcutOverride:
            ke = e
            if ke.key() == Qt.Key.Key_Tab and not (ke.modifiers() & Qt.KeyboardModifier.ControlModifier):
                e.accept()
                return True
            if not (ke.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
                e.accept()     # plain keys are terminal input, never app shortcuts
                return True
            if (ke.modifiers() & Qt.KeyboardModifier.ControlModifier and
                    not ke.modifiers() & Qt.KeyboardModifier.ShiftModifier and Qt.Key.Key_A <= ke.key() <= Qt.Key.Key_Z):
                e.accept()     # Ctrl+letter (Ctrl+C, Ctrl+L, Ctrl+K...) goes to the shell, not to app shortcuts
                return True
        return super().event(e)
