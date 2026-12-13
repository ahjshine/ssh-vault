"""Application preferences (non-sensitive) stored as JSON next to the vault.

All defaults live here. Each field may declare allowed values or a range; invalid stored values fall
back to the default, so a hand-edited or old settings.json can never break startup.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

CHOICES = {
    "landing_page": ("overview", "servers", "favorites", "sessions"),
    "theme": ("system", "light", "dark"),
    "density": ("comfortable", "compact"),
    "terminal_theme": ("vault-dark", "vault-light", "solarized-dark", "campbell"),
    "connection_method": ("integrated", "external"),
    "external_terminal": ("wt", "powershell", "cmd", "gitbash", "custom"),
    "auto_backup": ("off", "daily", "weekly"),
    "log_level": ("info", "debug"),
    "cli_access": ("allow", "confirm", "deny"),
    "server_view": ("list", "table"),
}
RANGES = {
    "max_unlock_minutes": (0, 1440), "max_session_minutes": (0, 1440),
    "font_size": (8, 16), "terminal_font_size": (7, 32), "scrollback": (500, 100000), "default_port": (1, 65535),
    "connect_timeout": (1, 300), "keepalive": (0, 3600), "retries": (0, 10), "auto_lock_minutes": (0, 1440),
    "clipboard_clear_seconds": (0, 600), "backup_retention": (1, 365), "health_check_minutes": (1, 1440),
}


@dataclass
class Settings:
    # General
    launch_at_login: bool = False
    start_minimized: bool = True
    minimize_to_tray: bool = True
    close_to_tray: bool = True
    landing_page: str = "overview"
    confirm_exit: bool = True
    confirm_disconnect: bool = True
    # Appearance
    theme: str = "system"
    accent: str = "#0a64d6"
    font_size: int = 10
    density: str = "comfortable"
    animations: bool = True
    terminal_theme: str = "vault-dark"
    terminal_font: str = "Cascadia Mono"
    terminal_font_size: int = 11
    scrollback: int = 5000
    server_view: str = "list"
    # Connections
    default_port: int = 22
    default_username: str = "root"
    connect_timeout: int = 10
    keepalive: int = 30
    retries: int = 1
    connection_method: str = "integrated"
    external_terminal: str = "wt"
    custom_terminal: str = ""          # e.g.  "C:\Tools\term.exe" -e {command}
    auto_start_tunnels: bool = True
    close_idle_connections: bool = True
    health_checks: bool = False
    health_check_minutes: int = 10
    # Security
    auto_lock_minutes: int = 15
    max_unlock_minutes: int = 0
    max_session_minutes: int = 0
    disconnect_on_lock: bool = False
    lock_on_session_lock: bool = True
    clipboard_clear_seconds: int = 20
    reveal_needs_master: bool = True
    cli_access: str = "allow"
    # Keyboard shortcuts ("" disables)
    hotkey_quick_connect: str = "Ctrl+Alt+S"   # global (works when the window is hidden)
    shortcut_quick_connect: str = "Ctrl+K"
    shortcut_lock: str = "Ctrl+L"
    shortcut_new_server: str = "Ctrl+N"
    shortcut_next_session: str = "Ctrl+PgDown"
    shortcut_prev_session: str = "Ctrl+PgUp"
    shortcut_close_session: str = "Ctrl+Shift+W"
    # Backup & storage
    vault_path: str = ""               # "" = <data dir>/vault.db
    backup_dir: str = ""               # "" = <data dir>/backups
    auto_backup: str = "weekly"
    backup_retention: int = 10
    last_auto_backup: float = 0.0
    # Advanced
    cli_enabled: bool = False
    log_level: str = "info"
    # State
    recent: list = field(default_factory=list)
    window_geometry: str = ""
    legacy_checked: bool = False

    SHORTCUT_FIELDS = ("hotkey_quick_connect", "shortcut_quick_connect", "shortcut_lock", "shortcut_new_server",
                       "shortcut_next_session", "shortcut_prev_session", "shortcut_close_session")
    NON_PREFERENCE = ("vault_path", "recent", "window_geometry", "legacy_checked", "last_auto_backup")

    # ------------------------------------------------------------------
    @classmethod
    def load(cls, path: Path) -> "Settings":
        s = cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        for f in fields(cls):
            if f.name in raw:
                v = s._coerce(f.name, raw[f.name])
                if v is not None:
                    setattr(s, f.name, v)
        s._path = path
        return s

    def _coerce(self, name: str, value):
        default = getattr(type(self)(), name)
        try:
            if isinstance(default, bool):
                v = bool(value)
            elif isinstance(default, int):
                v = int(value)
            elif isinstance(default, float):
                v = float(value)
            elif isinstance(default, list):
                v = list(value)
            else:
                v = str(value)
        except (TypeError, ValueError):
            return None
        if name in CHOICES and v not in CHOICES[name]:
            return None
        if name in RANGES and not RANGES[name][0] <= v <= RANGES[name][1]:
            return None
        return v

    def set(self, name: str, value) -> None:
        v = self._coerce(name, value)
        if v is None:
            raise ValueError(f"Invalid value for {name}: {value!r}")
        setattr(self, name, v)

    def save(self, path: Path | None = None) -> None:
        path = path or getattr(self, "_path")
        data = {k: v for k, v in asdict(self).items()}
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def reset_preferences(self) -> None:
        """Restore defaults for preferences only; keeps vault location, history and window state."""
        fresh = type(self)()
        for f in fields(self):
            if f.name not in self.NON_PREFERENCE:
                setattr(self, f.name, getattr(fresh, f.name))

    def push_recent(self, alias: str, limit: int = 8) -> None:
        self.recent = [alias] + [a for a in self.recent if a.lower() != alias.lower()]
        del self.recent[limit:]

    def shortcut_conflicts(self) -> list[tuple[str, str, str]]:
        seen: dict[str, str] = {}
        out = []
        for name in self.SHORTCUT_FIELDS:
            key = getattr(self, name).replace(" ", "").lower()
            if not key:
                continue
            if key in seen:
                out.append((seen[key], name, getattr(self, name)))
            else:
                seen[key] = name
        return out
