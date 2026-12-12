"""Design tokens, Qt palette/stylesheet and icon glyphs. All visual constants live here.

Contrast (WCAG): text on surface >= 12:1, muted text on surface >= 4.6:1 in both themes; accent buttons use
white text only when the accent is dark enough (checked at runtime).
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

LIGHT = {
    "window": "#f3f3f3", "surface": "#ffffff", "surface2": "#f7f7f7", "hover": "#ececec", "border": "#e0e0e0",
    "text": "#1a1a1a", "muted": "#5c5c5c", "danger": "#c42b1c", "warning": "#8a5300", "success": "#0f7b0f",
    "selection": "#dbe8fb", "prod_bg": "#fde7e9", "prod_text": "#8a1c13",
}
DARK = {
    "window": "#1f1f1f", "surface": "#2a2a2a", "surface2": "#303030", "hover": "#383838", "border": "#3d3d3d",
    "text": "#f2f2f2", "muted": "#b0b0b0", "danger": "#ff99a4", "warning": "#f5c542", "success": "#6ccb5f",
    "selection": "#27415e", "prod_bg": "#442726", "prod_text": "#ffb3ab",
}
ACCENTS = {"Blue": "#0a64d6", "Teal": "#00796b", "Purple": "#6b4fbb", "Graphite": "#4c5561", "Orange": "#b8520a",
           "Green": "#2e7d32"}
TAG_COLORS = ["", "#d13438", "#ca5010", "#986f0b", "#498205", "#038387", "#0078d4", "#8764b8", "#69797e"]

ICON_FONTS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")
GLYPH = {
    "home": "", "servers": "", "star": "", "star_fill": "", "terminal": "",
    "tunnel": "", "folder": "", "history": "", "settings": "", "add": "",
    "delete": "", "edit": "", "copy": "", "refresh": "", "lock": "",
    "unlock": "", "search": "", "play": "", "stop": "", "cancel": "",
    "more": "", "info": "", "warning": "", "chev_down": "", "chev_right": "",
    "eye": "", "eye_off": "", "upload": "", "download": "", "new_folder": "",
    "rename": "", "key": "", "globe": "", "connect": "", "import": "",
    "export": "", "up": "", "back": "", "shield": "", "duplicate": "",
    "list": "", "table": "", "flash": "", "tag": "", "external": "",
    "plug": "", "check": "", "clock": "", "pc": "",
}


class Theme:
    def __init__(self):
        self.dark = False
        self.t = dict(LIGHT)
        self.accent = "#0a64d6"
        self.font_size = 10
        self.compact = False
        self.animations = True
        self._icon_family = None

    # ------------------------------------------------------------------
    def resolve_dark(self, mode: str) -> bool:
        if mode == "dark":
            return True
        if mode == "light":
            return False
        try:
            return QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        except Exception:
            return False

    def apply(self, app: QApplication, mode: str, accent: str, font_size: int, density: str, animations: bool):
        self.dark = self.resolve_dark(mode)
        self.t = dict(DARK if self.dark else LIGHT)
        self.accent = accent if QColor(accent).isValid() else "#0a64d6"
        self.font_size = font_size
        self.compact = density == "compact"
        self.animations = animations
        app.setStyle("Fusion")
        f = QFont("Segoe UI Variable Text")
        if not QFontDatabase.hasFamily("Segoe UI Variable Text"):
            f = QFont("Segoe UI")
        f.setPointSize(font_size)
        app.setFont(f)
        app.setPalette(self.palette())
        app.setStyleSheet(self.stylesheet())

    def c(self, key: str) -> str:
        return self.accent if key == "accent" else self.t[key]

    def on_accent(self) -> str:
        col = QColor(self.accent)
        lum = (0.2126 * col.redF() ** 2.2 + 0.7152 * col.greenF() ** 2.2 + 0.0722 * col.blueF() ** 2.2)
        return "#ffffff" if lum < 0.35 else "#000000"

    def palette(self) -> QPalette:
        t = self.t
        p = QPalette()
        role = QPalette.ColorRole
        for r, k in ((role.Window, "window"), (role.Base, "surface"), (role.AlternateBase, "surface2"),
                     (role.WindowText, "text"), (role.Text, "text"), (role.ButtonText, "text"), (role.Button, "surface"),
                     (role.ToolTipBase, "surface"), (role.ToolTipText, "text"), (role.PlaceholderText, "muted"),
                     (role.Mid, "border"), (role.Midlight, "hover")):
            p.setColor(r, QColor(t[k]))
        p.setColor(role.Highlight, QColor(self.accent))
        p.setColor(role.HighlightedText, QColor(self.on_accent()))
        p.setColor(role.Link, QColor(self.accent))
        p.setColor(QPalette.ColorGroup.Disabled, role.Text, QColor(t["muted"]))
        p.setColor(QPalette.ColorGroup.Disabled, role.ButtonText, QColor(t["muted"]))
        p.setColor(QPalette.ColorGroup.Disabled, role.WindowText, QColor(t["muted"]))
        return p

    def _arrows(self) -> tuple[str, str]:
        """Draw small chevrons for spin boxes / combo boxes (QSS needs image files)."""
        import tempfile
        from pathlib import Path
        d = Path(tempfile.gettempdir()) / "sshvault-ui"
        d.mkdir(exist_ok=True)
        out = []
        for name, pts in (("up", [(2, 7), (5, 4), (8, 7)]), ("down", [(2, 4), (5, 7), (8, 4)])):
            px = QPixmap(20, 20)
            px.fill(Qt.GlobalColor.transparent)
            p = QPainter(px)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            from PySide6.QtGui import QPen
            p.setPen(QPen(QColor(self.t["muted"]), 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline([QPointF(x * 2, y * 2) for x, y in pts])
            p.end()
            f = d / f"{name}-{'dark' if self.dark else 'light'}.png"
            px.save(str(f))
            out.append(f.as_posix())
        return out[0], out[1]

    def stylesheet(self) -> str:
        t = self.t
        pad = 4 if self.compact else 6
        row = 26 if self.compact else 32
        a = self.accent
        on = self.on_accent()
        fs = self.font_size
        up, down = self._arrows()
        return f"""
QSpinBox::up-button, QSpinBox::down-button {{ border: none; width: 18px; background: transparent; }}
QSpinBox::up-arrow {{ image: url("{up}"); width: 10px; height: 10px; }}
QSpinBox::down-arrow, QComboBox::down-arrow {{ image: url("{down}"); width: 10px; height: 10px; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {t['hover']}; }}
* {{ outline: none; }}
QMainWindow, QDialog {{ background: {t['window']}; }}
QToolTip {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; padding: 4px 6px; }}
QLabel[role="title"] {{ font-size: {fs + 8}pt; font-weight: 600; }}
QLabel[role="section"] {{ font-size: {fs + 2}pt; font-weight: 600; }}
QLabel[role="muted"] {{ color: {t['muted']}; }}
QLabel[role="metric"] {{ font-size: {fs + 12}pt; font-weight: 600; }}
QLabel[role="danger"] {{ color: {t['danger']}; }}
QLabel[role="success"] {{ color: {t['success']}; }}
QLabel[role="warning"] {{ color: {t['warning']}; }}
QFrame[role="card"] {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 8px; }}
QFrame[role="banner-prod"] {{ background: {t['prod_bg']}; border-radius: 6px; }}
QFrame[role="banner-prod"] QLabel {{ color: {t['prod_text']}; font-weight: 600; }}
QFrame[role="sidebar"] {{ background: {t['window']}; border: none; }}
QFrame[role="hline"] {{ background: {t['border']}; max-height: 1px; min-height: 1px; border: none; }}
QListWidget#nav {{ background: transparent; border: none; }}
QListWidget#nav::item {{ min-height: {row}px; padding: 4px 8px; border-radius: 6px; margin: 1px 4px; color: {t['text']}; }}
QListWidget#nav::item:hover {{ background: {t['hover']}; }}
QListWidget#nav::item:selected {{ background: {t['surface']}; color: {t['text']}; font-weight: 600; }}
QPushButton {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']};
  border-radius: 6px; padding: {pad - 1}px 14px; min-height: 20px; }}
QPushButton:hover {{ background: {t['hover']}; }}
QPushButton:pressed {{ background: {t['surface2']}; }}
QPushButton:disabled {{ color: {t['muted']}; }}
QPushButton:focus, QToolButton:focus {{ border: 1px solid {a}; }}
QCheckBox:focus, QRadioButton:focus {{ background: {t['hover']}; border-radius: 4px; }}
QPushButton[kind="primary"] {{ background: {a}; color: {on}; border: 1px solid {a}; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {QColor(a).lighter(112).name()}; }}
QPushButton[kind="primary"]:disabled {{ background: {t['hover']}; color: {t['muted']}; border-color: {t['border']}; }}
QPushButton[kind="danger"] {{ color: {t['danger']}; }}
QPushButton[kind="flat"], QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: {pad - 2}px 8px; }}
QPushButton[kind="flat"]:hover, QToolButton:hover {{ background: {t['hover']}; }}
QToolButton:checked {{ background: {t['hover']}; border-color: {t['border']}; }}
QToolButton::menu-indicator {{ image: none; }}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QComboBox {{ background: {t['surface']}; color: {t['text']};
  border: 1px solid {t['border']}; border-radius: 6px; padding: {pad - 1}px 8px; selection-background-color: {a};
  selection-color: {on}; }}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {{ border: 1px solid {a}; }}
QLineEdit[invalid="true"] {{ border: 1px solid {t['danger']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {t['surface']}; border: 1px solid {t['border']}; selection-background-color: {t['selection']}; selection-color: {t['text']}; }}
QCheckBox, QRadioButton {{ spacing: 8px; }}
QTableView, QTreeView, QListView, QTreeWidget, QTableWidget {{ background: {t['surface']}; alternate-background-color: {t['surface2']};
  border: 1px solid {t['border']}; border-radius: 8px; gridline-color: {t['border']}; selection-background-color: {t['selection']};
  selection-color: {t['text']}; }}
QTableView::item, QTreeView::item {{ min-height: {row}px; padding: 0 6px; }}
QHeaderView::section {{ background: {t['surface']}; color: {t['muted']}; border: none; border-bottom: 1px solid {t['border']};
  padding: {pad}px 8px; font-weight: 600; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {t['muted']}; padding: {pad + 1}px 14px; border: none; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {t['text']}; border-bottom: 2px solid {a}; }}
QTabBar::tab:hover {{ color: {t['text']}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {t['muted']}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['border']}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QProgressBar {{ background: {t['hover']}; border: none; border-radius: 3px; height: 6px; text-align: center; max-height: 6px; }}
QProgressBar::chunk {{ background: {a}; border-radius: 3px; }}
QMenu {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 24px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {t['hover']}; }}
QMenu::item:disabled {{ color: {t['muted']}; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 4px 8px; }}
QSplitter::handle {{ background: {t['border']}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
"""

    # ---------------------------------------------------------------- icons
    def icon_family(self) -> str:
        if self._icon_family is None:
            self._icon_family = next((f for f in ICON_FONTS if QFontDatabase.hasFamily(f)), "")
        return self._icon_family

    def icon(self, name: str, color: str | None = None, size: int = 16) -> QIcon:
        glyph = GLYPH.get(name, "")
        fam = self.icon_family()
        icon = QIcon()
        if not glyph or not fam:
            return icon
        col = QColor(color or self.t["text"])
        for scale in (1, 2):
            px = QPixmap(QSize(size * scale, size * scale))
            px.fill(Qt.GlobalColor.transparent)
            p = QPainter(px)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            f = QFont(fam)
            f.setPixelSize(int(size * scale * 0.86))
            p.setFont(f)
            p.setPen(col)
            p.drawText(QRectF(0, 0, size * scale, size * scale), Qt.AlignmentFlag.AlignCenter, glyph)
            p.end()
            px.setDevicePixelRatio(scale)
            icon.addPixmap(px)
            dis = QColor(self.t["muted"])
            dpx = QPixmap(px.size())
            dpx.fill(Qt.GlobalColor.transparent)
            p = QPainter(dpx)
            p.setFont(f)
            p.setPen(dis)
            p.drawText(QRectF(0, 0, size * scale, size * scale), Qt.AlignmentFlag.AlignCenter, glyph)
            p.end()
            dpx.setDevicePixelRatio(scale)
            icon.addPixmap(dpx, QIcon.Mode.Disabled)
        return icon


def app_icon(locked: bool = False, accent: str = "#0a64d6") -> QIcon:
    """Drawn app/tray icon: rounded square with a terminal prompt; a lock badge when locked."""
    icon = QIcon()
    for s in (16, 20, 24, 32, 48, 64, 256):
        px = QPixmap(s, s)
        px.fill(Qt.GlobalColor.transparent)
        p = QPainter(px)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(accent))
        r = s * 0.06
        p.drawRoundedRect(QRectF(r, r, s - 2 * r, s - 2 * r), s * 0.22, s * 0.22)
        pen_w = max(1.5, s * 0.09)
        from PySide6.QtGui import QPen
        pen = QPen(QColor("white"), pen_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.drawPolyline([QPointF(s * .25, s * .30), QPointF(s * .45, s * .48),
                        QPointF(s * .25, s * .66)])
        p.drawLine(QPointF(s * .52, s * .68), QPointF(s * .74, s * .68))
        if locked:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#f2f2f2"))
            p.drawEllipse(QRectF(s * .52, s * .02, s * .46, s * .46))
            p.setBrush(QColor("#1a1a1a"))
            p.drawRoundedRect(QRectF(s * .62, s * .20, s * .26, s * .19), s * .03, s * .03)
            p.setPen(QPen(QColor("#1a1a1a"), max(1.0, s * .045)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(s * .665, s * .09, s * .17, s * .2), 0, 180 * 16)
        p.end()
        icon.addPixmap(px)
    return icon


THEME = Theme()
