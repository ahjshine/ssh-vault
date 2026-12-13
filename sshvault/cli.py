"""`sv` - optional command line for SSH Vault. Every command here also exists in the app.

    sv list [text]        servers and their commands
    sv ping [alias...]    reachability check (TCP connect to the SSH port)
    sv lock [--disconnect] | sv unlock   lock the running app / ask it to unlock
    sv connect <alias>    connect in this terminal (what the per-server commands run)
    sv open               open the SSH Vault window
"""
from __future__ import annotations

import argparse
import getpass
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from . import APP_NAME, __version__, paths


def _err(msg: str) -> int:
    print(f"sv: {msg}", file=sys.stderr)
    return 1


def _interactive() -> bool:
    """True only for a real console. (On Windows the NUL device reports isatty() == True.)"""
    if not sys.stdin or not sys.stdin.isatty():
        return False
    if os.name != "nt":
        return True
    import ctypes
    import msvcrt
    mode = ctypes.c_uint32()
    try:
        h = msvcrt.get_osfhandle(sys.stdin.fileno())
    except OSError:
        return False
    return bool(ctypes.windll.kernel32.GetConsoleMode(ctypes.c_void_p(h), ctypes.byref(mode)))


def _ctx():
    from .core.context import AppContext
    return AppContext()


def _table(rows, headers) -> str:
    w = [max(len(str(x)) for x in col) for col in zip(headers, *rows)]
    fmt = lambda r: "  ".join(str(x).ljust(n) for x, n in zip(r, w)).rstrip()  # noqa: E731
    return "\n".join([fmt(headers), fmt(["-" * n for n in w])] + [fmt(r) for r in rows])


def cmd_list(a) -> int:
    ctx = _ctx()
    servers = [s for s in ctx.vault.list_servers() if s.matches(a.query or "")]
    if not servers:
        print("No servers." if a.query else "No servers yet - add one in the SSH Vault app.")
        return 0
    from .core.models import AUTH_LABELS
    print(_table([[s.alias, s.name, s.target, s.environment or "-", AUTH_LABELS[s.auth_type]] for s in servers],
                 ["COMMAND", "NAME", "ADDRESS", "ENV", "SIGN-IN"]))
    return 0


def check_port(host: str, port: int, timeout: float = 3.0) -> tuple[bool, float | None, str]:
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout) as s:
            s.settimeout(timeout)
            try:
                banner = s.recv(64)
            except OSError:
                banner = b""
        return True, (time.perf_counter() - t0) * 1000, banner.split(b"\r")[0].split(b"\n")[0].decode("ascii", "replace")
    except socket.timeout:
        return False, None, "timed out"
    except OSError as e:
        return False, None, e.strerror or str(e)


def cmd_ping(a) -> int:
    ctx = _ctx()
    want = {x.lower() for x in a.aliases}
    servers = [s for s in ctx.vault.list_servers() if not want or s.alias.lower() in want]
    if not servers:
        print("No matching servers.")
        return 0
    with ThreadPoolExecutor(max_workers=min(32, len(servers))) as ex:
        res = list(ex.map(lambda s: check_port(s.host, s.port, a.timeout), servers))
    rows = [[s.alias, f"{s.host}:{s.port}", "UP" if ok else "DOWN", f"{ms:.0f} ms" if ms else "-", info]
            for s, (ok, ms, info) in zip(servers, res)]
    print(_table(rows, ["COMMAND", "ADDRESS", "STATUS", "LATENCY", "DETAIL"]))
    return 0 if all(r[0] for r in res) else 2


def _ensure_app_running() -> bool:
    from .win import ipc
    if ipc.request("ping") is not None:
        return True
    subprocess.Popen(paths.gui_command() + ["--background"], creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    for _ in range(100):
        time.sleep(0.1)
        if ipc.request("ping") is not None:
            return True
    return False


def cmd_lock(a) -> int:
    from .win import ipc
    r = ipc.request("lock_disconnect" if a.disconnect else "lock")
    if not r or not r.get("ok"):
        return _err((r or {}).get("error", "no lock confirmation from SSH Vault. Check the tray app."))
    print("Vault locked. Integrated sessions disconnected." if a.disconnect else "Vault locked.")
    return 0


def cmd_unlock(a) -> int:
    from .win import ipc
    if not _ensure_app_running():
        return _err(f"could not start {APP_NAME}.")
    print("Unlock the vault in the SSH Vault window...")
    r = ipc.request("unlock", wait_s=5)
    if r and r.get("ok"):
        print("Vault unlocked.")
        return 0
    return _err((r or {}).get("error", "unlock was cancelled."))


def _launch_material(alias: str, ticket: str | None):
    """Ask the running app for the connection material; fall back to unlocking here."""
    from .core.vault import record_from, server_from_record
    from .win import ipc
    if ipc.read_token():
        if not ticket:
            print("[sv] Waiting for SSH Vault (unlock it if asked)...", file=sys.stderr)
        r = ipc.request("get_launch", wait_s=5, alias=alias, ticket=ticket or "")
        if r is not None:
            if not r.get("ok"):
                raise RuntimeError(r.get("error", "refused"))
            s, sec, tunnels = server_from_record(r["server"])
            jump = server_from_record(r["jump"])[:2] if r.get("jump") else None
            return s, sec, tunnels, jump, r["timeout"], r["keepalive"], r["known_hosts"]
    if ticket:
        raise RuntimeError("Launch approval unavailable. Start a new connection from SSH Vault.")
    # App not running: unlock in this process only, nothing cached.
    ctx = _ctx()
    s = ctx.vault.get(alias)
    if s is None:
        raise RuntimeError(f"no server with the command '{alias}'. Try: sv list")
    if not _interactive():
        raise RuntimeError("the vault is locked and SSH Vault is not running.")
    for _ in range(3):
        try:
            ctx.vault.unlock(getpass.getpass(f"{APP_NAME} master password: "))
            ctx.log.add("unlock", detail="terminal")
            break
        except Exception as e:  # WrongPassword
            print(e, file=sys.stderr)
            ctx.log.add("unlock_failed", detail="terminal", level="warning")
    else:
        raise RuntimeError("too many wrong attempts.")
    try:
        if ctx.vault.get(alias) != s:
            raise RuntimeError("Server changed. Start a new connection.")
        tgt = ctx.target_for(s, external=True)
    except Exception:
        ctx.log.add("access_denied", s.alias, "external launch blocked", "warning")
        raise
    finally:
        ctx.vault.lock(notify=False)
    tunnels = [t for t in ctx.vault.list_tunnels(s.id) if t.auto_start] if ctx.settings.auto_start_tunnels else []
    jump = (tgt.jump.server, tgt.jump.secrets) if tgt.jump else None
    out = (s, tgt.secrets, tunnels, jump, tgt.timeout, tgt.keepalive, str(ctx.known_hosts_path))
    return out


def cmd_connect(a) -> int:
    from pathlib import Path
    from .ssh import external
    try:
        s, sec, tunnels, jump, timeout, keepalive, kh = _launch_material(a.alias, a.ticket)
    except Exception as e:
        rc = _err(str(e))
        _pause(a, rc)
        return rc
    if s.is_production:
        print(f"\x1b[41;97m PRODUCTION \x1b[0m {s.name} ({s.target})", file=sys.stderr)
    extra = list(a.ssh_args or [])
    if extra[:1] == ["--"]:
        extra = extra[1:]
    try:
        rc = external.run(s, sec, Path(kh), timeout, keepalive, tunnels, extra, jump)
    except RuntimeError as e:
        rc = _err(str(e))
    _record(s.alias, rc)
    _pause(a, rc)
    return rc


def _record(alias: str, rc: int) -> None:
    try:
        ctx = _ctx()
        s = ctx.vault.get(alias)
        if s:
            if rc == 255:
                ctx.log.add("connect_failed", alias, "terminal (ssh exit 255)", "warning")
            else:
                ctx.vault.record_connection(s.id)
                ctx.log.add("connect", alias, "terminal")
    except Exception:
        pass


def _pause(a, rc: int):
    if getattr(a, "pause_on_error", False) and rc not in (0, 130):
        try:
            input(f"\n[sv] The connection ended with code {rc}. Press Enter to close...")
        except EOFError:
            pass


def cmd_quit(a) -> int:
    """Exit the running app (sessions are disconnected). Used by the installer."""
    import time
    from .win import ipc
    if ipc.request("quit", wait_s=3) is None:
        print("SSH Vault is not running.")
        return 0
    for _ in range(50):
        time.sleep(0.2)
        if ipc.request("ping", wait_s=0.2) is None:
            print("SSH Vault exited.")
            return 0
    return _err("SSH Vault did not exit.")


def cmd_open(a) -> int:
    from .win import ipc
    if ipc.request("show") is None:
        subprocess.Popen(paths.gui_command(), creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sv", description=f"{APP_NAME} command line (optional).")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="COMMAND")
    sp = sub.add_parser("list", aliases=["ls"], help="list servers and their commands")
    sp.add_argument("query", nargs="?")
    sp.set_defaults(fn=cmd_list)
    sp = sub.add_parser("ping", aliases=["status"], help="check which servers are reachable")
    sp.add_argument("aliases", nargs="*")
    sp.add_argument("--timeout", type=float, default=3.0)
    sp.set_defaults(fn=cmd_ping)
    sp = sub.add_parser("lock", help="lock the vault in the running app")
    sp.add_argument("--disconnect", action="store_true", help="also end integrated sessions, transfers and tunnels")
    sp.set_defaults(fn=cmd_lock)
    sub.add_parser("unlock", help="unlock the vault (in the app window)").set_defaults(fn=cmd_unlock)
    sub.add_parser("open", help="open the SSH Vault window").set_defaults(fn=cmd_open)
    sub.add_parser("quit", help="exit the running SSH Vault app").set_defaults(fn=cmd_quit)
    sp = sub.add_parser("connect", aliases=["c"], help="connect to a server in this terminal")
    sp.add_argument("--ticket", help=argparse.SUPPRESS)
    sp.add_argument("--pause-on-error", action="store_true", help=argparse.SUPPRESS)
    sp.add_argument("alias")
    sp.add_argument("ssh_args", nargs=argparse.REMAINDER, help="remote command or extra ssh options")
    sp.set_defaults(fn=cmd_connect)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if os.environ.get("SSHVAULT_ASKPASS") == "1":
        from .ssh.external import askpass_main
        return askpass_main(argv)
    a = build_parser().parse_args(argv)
    if not getattr(a, "fn", None):
        build_parser().print_help()
        return 0
    try:
        return a.fn(a) or 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
