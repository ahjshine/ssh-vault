"""Filesystem locations. Everything per-user; nothing needs admin rights."""
from __future__ import annotations

import os
import sys
import sysconfig
from pathlib import Path

from . import APP_ID


def data_dir() -> Path:
    """Settings, vault, logs, known_hosts. Override with SSHVAULT_HOME (tests)."""
    env = os.environ.get("SSHVAULT_HOME")
    if env:
        p = Path(env)
    elif is_portable():
        p = app_dir() / "data"
    else:
        p = Path(os.environ.get("APPDATA") or Path.home()) / APP_ID
    p.mkdir(parents=True, exist_ok=True)
    return p


def legacy_data_dir() -> Path:
    """Data folder of the 0.1 'SSH Manager' prototype."""
    return Path(os.environ.get("APPDATA") or Path.home()) / "SSHManager"


def legacy_program_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "SSHManager"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def is_portable() -> bool:
    """Portable build: a 'portable.txt' next to SSHVault.exe keeps all data in a 'data' folder beside it."""
    return is_frozen() and (app_dir() / "portable.txt").exists()


def app_dir() -> Path:
    """Folder that holds SSHVault.exe / sv.exe when packaged."""
    return Path(sys.executable).resolve().parent


def gui_command() -> list[str]:
    if is_frozen():
        return [str(app_dir() / "SSHVault.exe")]
    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")
    return [str(pyw if pyw.exists() else py), "-m", "sshvault"]


def cli_command() -> list[str]:
    """Console CLI (used by shims, external terminals and as SSH_ASKPASS)."""
    if is_frozen():
        return [str(app_dir() / "sv.exe")]
    py = Path(sys.executable)
    # pip installs entry points in Scripts on Windows, even when python.exe is elsewhere.
    scripts = Path(sysconfig.get_path("scripts"))
    launcher = "sv.exe" if os.name == "nt" else "sv"
    for exe in (scripts / launcher, py.parent / launcher):
        if exe.is_file():
            return [str(exe)]
    if py.name.lower() == "pythonw.exe":
        py = py.with_name("python.exe")
    return [str(py), "-m", "sshvault.cli"]
