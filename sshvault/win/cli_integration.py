"""Optional terminal commands: one small shim per server alias plus `sv`, and the user PATH entry.

<data>/bin/<alias>.cmd   PowerShell, Command Prompt, Windows Terminal
<data>/bin-sh/<alias>    Git Bash (bash does not run .cmd files by bare name)

Our folder is appended to the *end* of the user PATH, so it can never shadow an existing command; an alias
that collides with an existing command is reported and no shim is written for it.
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import winreg
from dataclasses import dataclass
from pathlib import Path

from .. import paths

MARKER = "sshvault-shim"
LEGACY_MARKER = "sshmgr-shim"
BASHRC_BEGIN = "# >>> ssh-vault >>>"
BASHRC_END = "# <<< ssh-vault <<<"
LEGACY_BASHRC = ("# >>> ssh-mgr >>>", "# <<< ssh-mgr <<<")


@dataclass
class AliasStatus:
    alias: str
    state: str     # ok | conflict | missing
    detail: str = ""


def bin_dirs(home: Path) -> tuple[Path, Path]:
    return home / "bin", home / "bin-sh"


def _to_msys(path: str) -> str:
    p = path.replace("\\", "/")
    m = re.match(r"^([A-Za-z]):/(.*)$", p)
    return f"/{m.group(1).lower()}/{m.group(2)}" if m else p


def _cmd_shim(args: list[str]) -> str:
    return f"@echo off\r\nrem {MARKER}\r\n{subprocess.list2cmdline(args)} %*\r\n"


def _sh_shim(args: list[str]) -> str:
    parts = [_to_msys(args[0])] + args[1:]
    q = " ".join("'" + a.replace("'", "'\\''") + "'" for a in parts)
    return f"#!/bin/sh\n# {MARKER}\nexec {q} \"$@\"\n"


def _ours(p: Path) -> bool:
    try:
        head = p.read_text(encoding="utf-8", errors="ignore")[:200]
        return MARKER in head or LEGACY_MARKER in head
    except OSError:
        return False


def _conflict(alias: str, home: Path) -> str | None:
    """Path of an existing command with this name outside our folders, if any."""
    ours = {os.path.normcase(str(d)) for d in bin_dirs(home)}
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d or os.path.normcase(os.path.normpath(d)) in ours:
            continue
        hit = shutil.which(alias, path=d)
        if hit:
            return hit
    return None


def sync(home: Path, aliases: list[str]) -> list[AliasStatus]:
    """Write shims for every alias (and `sv`), remove shims we wrote for aliases that no longer exist."""
    cmd_dir, sh_dir = bin_dirs(home)
    cmd_dir.mkdir(parents=True, exist_ok=True)
    sh_dir.mkdir(parents=True, exist_ok=True)
    cli = paths.cli_command()
    wanted = {"sv": cli}
    report: list[AliasStatus] = []
    for a in aliases:
        hit = _conflict(a, home)
        if hit:
            report.append(AliasStatus(a, "conflict", f"'{a}' already runs {hit}"))
            continue
        wanted[a] = cli + ["connect", a]
        report.append(AliasStatus(a, "ok"))
    for name, args in wanted.items():
        (cmd_dir / f"{name}.cmd").write_bytes(_cmd_shim(args).encode("utf-8"))
        (sh_dir / name).write_bytes(_sh_shim(args).encode("utf-8"))
    keep = {n.lower() for n in wanted}
    for p in list(cmd_dir.glob("*")) + list(sh_dir.glob("*")):
        name = p.stem if p.suffix.lower() == ".cmd" else p.name
        if p.is_file() and name.lower() not in keep and _ours(p):
            p.unlink(missing_ok=True)
    return report


def remove_all(home: Path) -> None:
    for d in bin_dirs(home):
        if d.exists():
            for p in d.iterdir():
                if p.is_file() and _ours(p):
                    p.unlink(missing_ok=True)
            try:
                d.rmdir()
            except OSError:
                pass


def check(home: Path, aliases: list[str]) -> list[AliasStatus]:
    cmd_dir, _ = bin_dirs(home)
    out = []
    for a in aliases:
        hit = _conflict(a, home)
        if hit:
            out.append(AliasStatus(a, "conflict", f"'{a}' already runs {hit}"))
        elif not (cmd_dir / f"{a}.cmd").exists():
            out.append(AliasStatus(a, "missing", "Shim file missing — press Repair"))
        else:
            out.append(AliasStatus(a, "ok"))
    return out


# --------------------------------------------------------------------- PATH
def _broadcast():
    try:
        r = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x1A, 0, "Environment", 0x2, 3000, ctypes.byref(r))
    except Exception:
        pass


def _read_path() -> tuple[list[str], int]:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ) as k:
        try:
            val, typ = winreg.QueryValueEx(k, "Path")
        except FileNotFoundError:
            return [], winreg.REG_EXPAND_SZ
    return [e for e in val.split(";") if e], typ


def _write_path(entries: list[str], typ: int):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "Path", 0, typ, ";".join(entries))
    _broadcast()


def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.expandvars(p)))


def path_registered(home: Path) -> bool:
    entries, _ = _read_path()
    return _norm(str(bin_dirs(home)[0])) in {_norm(e) for e in entries}


def register_path(home: Path) -> None:
    entries, typ = _read_path()
    target = str(bin_dirs(home)[0])
    if _norm(target) not in {_norm(e) for e in entries}:
        _write_path(entries + [target], typ)
    _bashrc(home, add=True)


def unregister_path(home: Path, extra_dirs: list[Path] = ()) -> None:
    entries, typ = _read_path()
    drop = {_norm(str(bin_dirs(home)[0]))} | {_norm(str(d)) for d in extra_dirs}
    kept = [e for e in entries if _norm(e) not in drop]
    if kept != entries:
        _write_path(kept, typ)
    _bashrc(home, add=False)


def _bashrc(home: Path, add: bool) -> None:
    rc = Path.home() / ".bashrc"
    if not rc.exists() and not add:
        return
    text = rc.read_text(encoding="utf-8", errors="replace") if rc.exists() else ""
    for begin, end in ((BASHRC_BEGIN, BASHRC_END), LEGACY_BASHRC):
        text = re.sub(re.escape(begin) + r".*?" + re.escape(end) + r"\n?", "", text, flags=re.S)
    text = text.rstrip("\n")
    if add:
        sh = _to_msys(str(bin_dirs(home)[1]))
        text += ("\n\n" if text else "") + (f"{BASHRC_BEGIN}\n# SSH Vault server commands for Git Bash\n"
                                             f"case \":$PATH:\" in *\":{sh}:\"*) ;; *) export PATH=\"$PATH:{sh}\" ;; esac\n"
                                             f"{BASHRC_END}\n")
    elif text:
        text += "\n"
    rc.write_text(text, encoding="utf-8", newline="\n")


# ------------------------------------------------------- 0.1 prototype cleanup
def legacy_install_present() -> bool:
    return (paths.legacy_program_dir() / "venv").exists() or (paths.legacy_data_dir() / "bin").exists()


def remove_legacy_install() -> list[str]:
    """Remove the 0.1 command-line install (program, PATH entry, shims, Start menu shortcut, bashrc block).
    The 0.1 vault file is left in place."""
    done = []
    legacy_bin = paths.legacy_data_dir() / "bin"
    entries, typ = _read_path()
    kept = [e for e in entries if _norm(e) != _norm(str(legacy_bin))]
    if kept != entries:
        _write_path(kept, typ)
        done.append("Removed the old command folder from PATH")
    for d in (legacy_bin, paths.legacy_data_dir() / "bin-sh"):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
    (paths.legacy_data_dir() / "session.bin").unlink(missing_ok=True)
    lnk = Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\SSH Manager.lnk"
    if lnk.exists():
        lnk.unlink()
        done.append("Removed the old Start menu shortcut")
    prog = paths.legacy_program_dir()
    if prog.exists():
        shutil.rmtree(prog, ignore_errors=True)
        done.append("Removed the old program files")
    rc = Path.home() / ".bashrc"
    if rc.exists():
        text = rc.read_text(encoding="utf-8", errors="replace")
        new = re.sub(re.escape(LEGACY_BASHRC[0]) + r".*?" + re.escape(LEGACY_BASHRC[1]) + r"\n?", "", text, flags=re.S)
        if new != text:
            rc.write_text(new, encoding="utf-8", newline="\n")
            done.append("Removed the old Git Bash line from .bashrc")
    return done
