"""Optional command-line integration: shims, `sv`, and the full alias -> app (IPC) -> ssh.exe path."""
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from conftest import add_server

ROOT = Path(__file__).resolve().parents[1]


def _sv(*args, timeout=60):
    return subprocess.run([sys.executable, "-m", "sshvault.cli", *args], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=timeout, cwd=ROOT, env=os.environ.copy())


def test_shims_created_conflicts_skipped_and_cleaned(home):
    from sshvault.win import cli_integration as ci
    rep = {r.alias: r for r in ci.sync(home, ["web", "hostname"])}
    cmd_dir, sh_dir = ci.bin_dirs(home)
    assert rep["web"].state == "ok" and (cmd_dir / "web.cmd").exists() and (sh_dir / "web").exists()
    assert (cmd_dir / "sv.cmd").exists()
    # 'hostname' is a real Windows command: never shadowed
    assert rep["hostname"].state == "conflict" and not (cmd_dir / "hostname.cmd").exists()
    shim = (cmd_dir / "web.cmd").read_text(encoding="utf-8")
    assert "connect web" in shim and ci.MARKER in shim
    # a file we did not write is left alone
    (cmd_dir / "mine.cmd").write_text("@echo mine\n")
    ci.sync(home, [])                                  # alias removed from the vault
    assert not (cmd_dir / "web.cmd").exists() and (cmd_dir / "mine.cmd").exists()
    ci.remove_all(home)
    assert not (cmd_dir / "sv.cmd").exists() and (cmd_dir / "mine.cmd").exists()
    assert [r.state for r in ci.check(home, ["web"])] == ["missing"]


def test_sv_list_and_ping(ctx, sshd):
    add_server(ctx, sshd, "alpha", name="Alpha box", environment="staging")
    r = _sv("list")
    assert r.returncode == 0 and "alpha" in r.stdout and "Alpha box" in r.stdout
    assert "S3cret" not in r.stdout                    # metadata only
    r = _sv("ping", "alpha")
    assert r.returncode == 0 and "alpha" in r.stdout and "up" in r.stdout.lower()


def test_sv_connect_without_app_refuses_non_interactive(ctx, sshd):
    add_server(ctx, sshd, "beta")
    ctx.vault.lock()
    r = _sv("connect", "beta", "--", "uptime")
    assert r.returncode != 0 and "locked" in r.stderr.lower()


def test_alias_shim_end_to_end_through_running_app(ctx, sshd):
    """Type the alias in a terminal -> shim -> sv -> IPC to the running app -> ssh.exe (askpass) -> server."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import test_gui as G
    from sshvault.app import VaultApp
    from sshvault.ssh.external import find_ssh
    from sshvault.win import cli_integration as ci
    try:
        find_ssh()
    except RuntimeError:
        pytest.skip("OpenSSH client not installed")
    add_server(ctx, sshd, "gamma")
    import paramiko  # trust the test server's key first (otherwise ssh asks in a dialog)
    ctx.hostkeys.trust("127.0.0.1", sshd.port, sshd.host_key)
    app = VaultApp(G.QAPP, ctx, background=True)
    try:
        ci.sync(ctx.home, ["gamma"])
        shim = ci.bin_dirs(ctx.home)[0] / "gamma.cmd"
        box = {}

        def run():
            box["r"] = subprocess.run(["cmd.exe", "/c", str(shim), "whoami-test"], capture_output=True, text=True,
                                      stdin=subprocess.DEVNULL, timeout=90, env=os.environ.copy())
        th = threading.Thread(target=run, daemon=True)
        th.start()
        assert G.wait_until(lambda: not th.is_alive(), 90)
        r = box["r"]
        assert r.returncode == 0, r.stderr
        assert "OK user=tester auth=password cmd=whoami-test" in r.stdout
        assert "S3cret" not in r.stdout + r.stderr
        events = [(e["event"], e["alias"]) for e in ctx.log.entries()]
        assert ("cli_access", "gamma") in events
        # `sv lock` reaches the app
        box.clear()
        th = threading.Thread(target=lambda: box.update(r=_sv("lock")), daemon=True)
        th.start()
        assert G.wait_until(lambda: not th.is_alive(), 30)
        assert box["r"].returncode == 0 and not ctx.vault.is_unlocked
    finally:
        app._shutdown()
        app.ipc.server.close()
