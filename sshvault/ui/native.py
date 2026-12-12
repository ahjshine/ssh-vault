"""Lightweight native message sink: the global Quick Connect hotkey and Windows session-lock notifications.

Lives for the whole process (the main window may not exist: it is created on demand and released when the app
goes back to the tray). It is a never-shown QWidget, which gives a real HWND without a backing store or layout.
Both features are event-driven (WM_HOTKEY, WM_WTSSESSION_CHANGE): nothing polls.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QByteArray, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

WM_HOTKEY = 0x0312
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 0x7
WTS_CONSOLE_DISCONNECT = 0x2
WTS_REMOTE_DISCONNECT = 0x4
HOTKEY_ID = 0x5356
MOD_NOREPEAT = 0x4000


class NativeHost(QWidget):
    def __init__(self, on_hotkey, on_session_lock):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.on_hotkey, self.on_session_lock = on_hotkey, on_session_lock
        self.hotkey_registered = False
        self.winId()                                   # create the native window now (never shown)
        try:
            ctypes.windll.wtsapi32.WTSRegisterSessionNotification(wintypes.HWND(int(self.winId())), 0)
        except (AttributeError, OSError):
            pass

    def register_hotkey(self, seq: str) -> bool:
        user32 = ctypes.windll.user32
        hwnd = wintypes.HWND(int(self.winId()))
        if self.hotkey_registered:
            user32.UnregisterHotKey(hwnd, HOTKEY_ID)
            self.hotkey_registered = False
        parsed = parse_hotkey(seq)
        if not parsed or QGuiApplication.platformName() != "windows":
            return False
        mods, vk = parsed
        self.hotkey_registered = bool(user32.RegisterHotKey(hwnd, HOTKEY_ID, mods | MOD_NOREPEAT, vk))
        return self.hotkey_registered

    def nativeEvent(self, event_type: QByteArray, message):
        if bytes(event_type) == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                QTimer.singleShot(0, self.on_hotkey)
                return True, 0
            if msg.message == WM_WTSSESSION_CHANGE and msg.wParam in (WTS_SESSION_LOCK, WTS_CONSOLE_DISCONNECT,
                                                                       WTS_REMOTE_DISCONNECT):
                QTimer.singleShot(0, self.on_session_lock)
        return super().nativeEvent(event_type, message)

    def close_native(self):
        try:
            hwnd = wintypes.HWND(int(self.winId()))
            if self.hotkey_registered:
                ctypes.windll.user32.UnregisterHotKey(hwnd, HOTKEY_ID)
            ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(hwnd)
        except (AttributeError, OSError):
            pass


_SPECIAL_VK = {"space": 0x20, "tab": 0x09, "return": 0x0D, "enter": 0x0D, "esc": 0x1B, "insert": 0x2D, "ins": 0x2D,
               "del": 0x2E, "delete": 0x2E, "home": 0x24, "end": 0x23, "pgup": 0x21, "pgdown": 0x22,
               "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "`": 0xC0, "-": 0xBD, "=": 0xBB,
               "[": 0xDB, "]": 0xDD, ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF, "\\": 0xDC}


def parse_hotkey(seq: str) -> tuple[int, int] | None:
    """'Ctrl+Alt+S' -> (MOD_CONTROL|MOD_ALT, VK_S). Returns None for empty/unsupported or modifier-less keys."""
    if not seq:
        return None
    parts = [p.strip() for p in seq.replace(" ", "").split("+")]
    # a literal '+' key would produce an empty trailing part
    if parts and parts[-1] == "" and seq.endswith("++"):
        parts = parts[:-2] + ["="]
    mods = 0
    for p in parts[:-1]:
        mods |= {"ctrl": 0x2, "alt": 0x1, "shift": 0x4, "meta": 0x8, "win": 0x8}.get(p.lower(), 0)
    key = parts[-1].lower() if parts else ""
    if len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x6F + int(key[1:])
    else:
        vk = _SPECIAL_VK.get(key)
    if not vk or not mods:
        return None
    return mods, vk
