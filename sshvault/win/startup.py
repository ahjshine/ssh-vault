"""Launch at sign-in via the per-user Run key (no admin rights needed)."""
from __future__ import annotations

import subprocess
import winreg
from dataclasses import dataclass
from pathlib import Path

from .. import APP_NAME, paths

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
VALUE = APP_NAME


@dataclass
class StartupStatus:
    registered: bool
    target_exists: bool
    disabled_by_user: bool   # turned off in Task Manager > Startup apps
    command: str

    @property
    def working(self) -> bool:
        return self.registered and self.target_exists and not self.disabled_by_user

    def describe(self) -> str:
        if not self.registered:
            return "Off"
        if not self.target_exists:
            return "Broken: the registered program no longer exists (press Repair)"
        if self.disabled_by_user:
            return "Turned off in Task Manager > Startup apps"
        return "On — SSH Vault starts in the tray when you sign in"


def desired_command() -> str:
    return subprocess.list2cmdline(paths.gui_command() + ["--background"])


def status() -> StartupStatus:
    cmd = ""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            cmd, _ = winreg.QueryValueEx(k, VALUE)
    except FileNotFoundError:
        return StartupStatus(False, False, False, "")
    exe = _first_arg(cmd)
    disabled = False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY) as k:
            data, _ = winreg.QueryValueEx(k, VALUE)
            disabled = bool(data) and data[0] in (1, 3)   # 2 = enabled, odd = disabled
    except (FileNotFoundError, OSError):
        pass
    return StartupStatus(True, Path(exe).exists(), disabled, cmd)


def enable() -> StartupStatus:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        winreg.SetValueEx(k, VALUE, 0, winreg.REG_SZ, desired_command())
    try:   # clear a stale "disabled" flag so re-enabling from the app really enables it
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, VALUE)
    except OSError:
        pass
    return status()


def disable() -> StartupStatus:
    for key in (RUN_KEY, APPROVED_KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, VALUE)
        except OSError:
            pass
    return status()


def repair_if_stale(want_enabled: bool) -> StartupStatus:
    """Called at app start: make the registry match the setting and the current exe location."""
    st = status()
    if want_enabled and (not st.registered or st.command != desired_command()):
        return enable()
    if not want_enabled and st.registered:
        return disable()
    return st


def _first_arg(cmd: str) -> str:
    cmd = cmd.strip()
    if cmd.startswith('"'):
        return cmd[1:].split('"', 1)[0]
    return cmd.split(" ", 1)[0]
