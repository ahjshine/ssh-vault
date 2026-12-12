"""Launch a program, let it settle, then measure memory (process + children) and idle CPU from outside.

Usage: python packaging/measure_idle.py [--settle S] [--cpu-window S] [--isolate] -- program [args...]
--isolate runs it with a fresh temporary SSHVAULT_HOME / APPDATA / LOCALAPPDATA (for SSH Vault itself).
Only the process started here is stopped afterwards.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bench_memory as B  # noqa: E402  (win32 helpers only; its scenario code runs only under __main__)

MB = 1024 * 1024


def _name(pid: int) -> str:
    import ctypes
    from ctypes import wintypes
    h = B.k32.OpenProcess(0x1000, False, pid)
    buf = ctypes.create_unicode_buffer(520)
    n = wintypes.DWORD(520)
    B.k32.QueryFullProcessImageNameW(wintypes.HANDLE(h), 0, buf, ctypes.byref(n))
    B.k32.CloseHandle(wintypes.HANDLE(h))
    return Path(buf.value).name or str(pid)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--settle", type=float, default=15)
    ap.add_argument("--cpu-window", type=float, default=60)
    ap.add_argument("--isolate", action="store_true")
    ap.add_argument("--init-vault", action="store_true", help="with --isolate: create a locked vault first")
    ap.add_argument("--label", default="")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args()
    cmd = a.cmd[1:] if a.cmd and a.cmd[0] == "--" else a.cmd
    if Path(cmd[0]).exists():
        cmd[0] = str(Path(cmd[0]).resolve())
    env = dict(os.environ)
    tmp = None
    if a.isolate:
        tmp = Path(tempfile.mkdtemp(prefix="svidle-"))
        env.update(SSHVAULT_HOME=str(tmp / "home"), APPDATA=str(tmp / "appdata"), LOCALAPPDATA=str(tmp / "local"))
        if a.init_vault:
            # same on-disk format as the app; synthetic master password; the measured app starts locked in the tray
            saved = dict(os.environ)
            os.environ.update({k: env[k] for k in ("SSHVAULT_HOME", "APPDATA", "LOCALAPPDATA")})
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            from sshvault.core.context import AppContext
            c = AppContext()
            c.vault.initialize("synthetic master password 1")
            c.vault.close()
            os.environ.clear()
            os.environ.update(saved)
    p = subprocess.Popen(cmd, env=env)
    try:
        time.sleep(a.settle)
        start = B.total_mem(p.pid)
        c0 = B.cpu_seconds(p.pid) + sum(B.cpu_seconds(c) for c in B.descendants(p.pid))
        t0 = time.monotonic()
        peak = dict(start)
        while time.monotonic() - t0 < a.cpu_window:
            time.sleep(1)
            m = B.total_mem(p.pid)
            for k in ("pws", "ws", "commit"):
                peak[k] = max(peak[k], m[k])
        c1 = B.cpu_seconds(p.pid) + sum(B.cpu_seconds(c) for c in B.descendants(p.pid))
        dt = time.monotonic() - t0
        end = B.total_mem(p.pid)
        cpu_pct = (c1 - c0) / dt * 100 / os.cpu_count()
        names = [_name(x) for x in [p.pid] + B.descendants(p.pid)]
        out = {"label": a.label or Path(cmd[0]).name, "procs": names,
               "pws_mb": round(end["pws"] / MB, 1), "ws_mb": round(end["ws"] / MB, 1),
               "commit_mb": round(end["commit"] / MB, 1), "peak_pws_mb": round(peak["pws"] / MB, 1),
               "cpu_ms": round((c1 - c0) * 1000), "cpu_window_s": round(dt), "cpu_percent_total": round(cpu_pct, 4)}
        print(json.dumps(out))
    finally:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
