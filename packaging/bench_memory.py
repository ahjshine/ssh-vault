"""Measure SSH Vault memory and CPU in the budget scenarios (Windows).

Runs the real application (VaultApp + MainWindow + SessionManager, real event loop) with an isolated data folder,
against the local test SSH server started in a SEPARATE process (so the server is not counted). Synthetic
credentials only; nothing touches the user's vault.

Reported per scenario, for the app process plus all of its child processes:
  pws   private working set  (what Task Manager's "Memory" column shows)
  ws    working set          (private + shared pages currently in RAM)
  commit private bytes       (committed private memory, includes paged-out)
Peak values are sampled every 50 ms during each scenario.

Usage:  python packaging/bench_memory.py [--json out.json]
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TMP: Path = Path()     # set in main(): importing this module for its helpers changes nothing
MASTER = "bench master password 1"

# ------------------------------------------------------------------ win32 memory
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)


class PMC_EX2(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                ("PrivateUsage", ctypes.c_size_t), ("PrivateWorkingSetSize", ctypes.c_size_t),
                ("SharedCommitUsage", ctypes.c_ulonglong)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


k32.OpenProcess.restype = wintypes.HANDLE
k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
k32.CloseHandle.argtypes = [wintypes.HANDLE]
psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]


EXCLUDE: set[int] = set()   # process trees not to count (the benchmark's own test SSH server)


def descendants(pid: int) -> list[int]:
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    e = PROCESSENTRY32W()
    e.dwSize = ctypes.sizeof(e)
    parent = {}
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        parent[e.th32ProcessID] = e.th32ParentProcessID
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    out, frontier = [], [pid]
    while frontier:
        p = frontier.pop()
        kids = [c for c, pp in parent.items() if pp == p and c != p and c not in EXCLUDE]
        out += kids
        frontier += kids
    return out


def proc_mem(pid: int) -> tuple[int, int, int]:
    h = k32.OpenProcess(0x1000 | 0x0010, False, pid)     # QUERY_LIMITED_INFORMATION | VM_READ
    if not h:
        return 0, 0, 0
    c = PMC_EX2()
    c.cb = ctypes.sizeof(c)
    psapi.GetProcessMemoryInfo(h, ctypes.byref(c), c.cb)
    k32.CloseHandle(h)
    return c.PrivateWorkingSetSize, c.WorkingSetSize, c.PrivateUsage


def total_mem(pid: int) -> dict:
    pids = [pid] + descendants(pid)
    t = [sum(x) for x in zip(*(proc_mem(p) for p in pids))]
    return {"pws": t[0], "ws": t[1], "commit": t[2], "procs": len(pids)}


def cpu_seconds(pid: int = 0) -> float:
    """Kernel + user CPU time of a process (own process when pid is 0)."""
    if not pid:
        return time.process_time()
    h = k32.OpenProcess(0x1000, False, pid)
    ft = [wintypes.FILETIME() for _ in range(4)]
    k32.GetProcessTimes(wintypes.HANDLE(h), *[ctypes.byref(f) for f in ft])
    k32.CloseHandle(wintypes.HANDLE(h))
    v = lambda f: (f.dwHighDateTime << 32 | f.dwLowDateTime) / 1e7  # noqa: E731
    return v(ft[2]) + v(ft[3])


class Sampler:
    def __init__(self, pid):
        self.pid, self.peak, self._run = pid, {"pws": 0, "ws": 0, "commit": 0}, True
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while self._run:
            m = total_mem(self.pid)
            for k in self.peak:
                self.peak[k] = max(self.peak[k], m[k])
            time.sleep(0.05)

    def reset(self):
        self.peak = {k: 0 for k in self.peak}


MB = 1024 * 1024
SFTP_MB = 32          # file size for the SFTP scenario; memory must stay far below it (streaming)


def fmt(m):
    return f"{m['pws'] / MB:6.1f}  {m['ws'] / MB:6.1f}  {m['commit'] / MB:6.1f}"


# ------------------------------------------------------------------- scenario run
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--idle-seconds", type=float, default=20)
    a = ap.parse_args()
    global TMP
    TMP = Path(tempfile.mkdtemp(prefix="svbench-"))
    os.environ.update(SSHVAULT_HOME=str(TMP / "home"), APPDATA=str(TMP / "appdata"), LOCALAPPDATA=str(TMP / "local"))

    # test SSH server in its own process
    srv = subprocess.Popen([sys.executable, "-c", (
        "import sys, time, pathlib; sys.path.insert(0, r'%s');"
        "from sshd import TestSSHServer, USER, PASSWORD; s = TestSSHServer(pathlib.Path(r'%s'));"
        "print(s.port, USER, PASSWORD, flush=True); time.sleep(3600)") % (ROOT / "tests", TMP / "sftp")],
        stdout=subprocess.PIPE, text=True)
    # the server (and its paramiko import) lives in that process; only its port and test login come back
    port, USER, PASSWORD = srv.stdout.readline().split(" ", 2)
    port, PASSWORD = int(port), PASSWORD.rstrip("\n")
    EXCLUDE.add(srv.pid)          # the server is a child of this process but not part of the app

    os.environ.setdefault("QT_QPA_PLATFORM", "windows")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    qapp = QApplication([sys.argv[0]])
    qapp.setQuitOnLastWindowClosed(False)
    from sshvault.app import VaultApp
    from sshvault.core.context import AppContext
    from sshvault.core.models import Server, ServerSecrets, Tunnel

    pid = os.getpid()
    results = []

    def pump(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            qapp.processEvents()
            time.sleep(0.01)

    def wait(cond, timeout=30):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            qapp.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        raise TimeoutError

    def record(name, settle=3.0, budget=None):
        pump(settle)
        m = total_mem(pid)
        row = {"scenario": name, "now": m, "peak": dict(sampler.peak), "budget_mb": budget}
        results.append(row)
        ok = "" if budget is None else ("  OK" if m["pws"] / MB <= budget else "  OVER")
        print(f"{name:44s} {fmt(m)}   peak {fmt(sampler.peak)}{ok}", flush=True)
        sampler.reset()

    print(f"{'scenario':44s} {'pws':>6s}  {'ws':>6s}  {'commit':>6s}   (MB; peak sampled every 50 ms)")
    # 1. idle in tray, locked (what runs all day after sign-in)
    ctx = AppContext()
    ctx.vault.initialize(MASTER)
    for i in range(3):
        ctx.vault.add_server(Server(alias=f"bench{i}", name=f"bench{i}", host="127.0.0.1", port=port, username=USER),
                             ServerSecrets(secret=PASSWORD.encode()))
    ctx.vault.lock()
    sampler = Sampler(pid)                     # start after vault creation (its Argon2 run is a one-off)
    app = VaultApp(qapp, ctx, background=True)

    class P:  # accept the test server's host key
        def confirm_host_key(self, *a): return True
        def host_key_changed(self, *a): return False
        def ask_secret(self, *a, **k): return None
    app.prompter = P()      # used when the session manager is created on first connect (not touched before)
    record("1  tray, locked, 4 s after start", settle=4, budget=30)
    record("1b tray, locked, after startup trim", settle=9, budget=30)
    print(f"   modules loaded: paramiko={'paramiko' in sys.modules} pyte={'pyte' in sys.modules} "
          f"window={app._window is not None}", flush=True)
    idle_cpu = None

    # 2. unlock + main window
    ctx.vault.unlock(MASTER)
    app.window.show()
    app.window.show_page("overview")
    record("2  window open (overview)", budget=70)
    for page in ("servers", "sessions", "tunnels", "transfers", "activity", "settings"):
        app.window.show_page(page)
        pump(0.3)
    app.window.show_page("servers")
    record("2b window open, every page visited", budget=70)
    app.window.hide()
    record("2c window closed to tray (no sessions)", settle=14, budget=30)
    print(f"   window released: {app._window is None}", flush=True)

    # 3. sessions
    servers = ctx.vault.list_servers()
    sp = app.window.pages["sessions"]
    app.connect_server(servers[0], external=False)
    wait(lambda: sp.tabs.count() == 1 and sp.tabs.widget(0).sess.alive)
    record("3  one integrated SSH session", budget=90)
    for s in servers[1:]:
        app.connect_server(s, external=False)
    wait(lambda: sp.tabs.count() == 3 and all(sp.tabs.widget(i).sess.alive for i in range(3)))
    # produce scrollback in every terminal
    for i in range(3):
        sp.tabs.widget(i).sess.write(b"seq 20000\r")
    wait(lambda: all("done" in "".join(sp.tabs.widget(i).term.screen.display) for i in range(3)), 120)
    record("4  three sessions (+scrollback output)", budget=120)

    # 5. SFTP + tunnel
    import socket
    big = TMP / "big.bin"
    with open(big, "wb") as f:
        for _ in range(SFTP_MB):
            f.write(os.urandom(MB))
    with socket.socket() as sk:
        sk.bind(("127.0.0.1", 0))
        lport = sk.getsockname()[1]
    t = ctx.vault.save_tunnel(Tunnel(server_id=servers[0].id, kind="L", name="t", bind_port=lport,
                                     dest_host="127.0.0.1", dest_port=port))
    app.sessions.start_tunnel(t)
    wait(lambda: app.sessions.tunnel_state(t) == "running")
    tp = app.window.pages["transfers"]
    app.window.show_page("transfers")
    tp.open_for(servers[1])
    wait(lambda: tp.sftp is not None)
    tp.upload_paths([str(big)])
    wait(lambda: (TMP / "sftp" / "big.bin").exists() and (TMP / "sftp" / "big.bin").stat().st_size == SFTP_MB * MB, 600)
    dl = TMP / "dl"
    dl.mkdir()
    tp.set_local(str(dl))
    tp.download_paths(["/big.bin"])
    wait(lambda: (dl / "big.bin").exists() and (dl / "big.bin").stat().st_size == SFTP_MB * MB, 600)
    record(f"5  3 sessions + tunnel + {SFTP_MB} MB SFTP up/down", budget=150)

    # 6. back to tray with sessions still running
    app.window.hide()
    record("6  window closed to tray, sessions kept", settle=14, budget=120)
    sp = app.window.pages["sessions"]
    alive = sp.tabs.count() == 3 and all(sp.tabs.widget(i).sess.alive for i in range(3))
    kept = sorted(app.window.pages)
    print(f"   sessions still alive after release: {alive}; pages kept: {kept}", flush=True)
    app.window.hide()
    pump(0.5)

    # 7. everything closed
    tp = app.window.pages.get("transfers")
    if tp is not None:
        tp.close_sftp()
    app.sessions.stop_tunnel(t)
    for sv in servers:
        app.disconnect_server(sv.id)
    pump(1)
    ctx.vault.lock()
    app.window.hide()
    record("7  all closed, locked, in tray", settle=14, budget=30)
    print(f"   window released: {app._window is None}; connections left: {len(app.sessions.connections)}")

    app._shutdown()
    srv.kill()
    if a.json:
        Path(a.json).write_text(json.dumps({"idle_cpu_percent": idle_cpu, "results": results}, indent=2))
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    main()
