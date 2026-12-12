"""SSH engine tests against an in-process server: auth methods, host keys, jump host, SFTP, tunnels,
and the ssh.exe path used by alias commands (private pipe agent + askpass)."""
import socket
import threading
import time
from pathlib import Path

import paramiko
import pytest
from conftest import PASSWORD, USER, AutoPrompter, add_server

from sshvault.core.models import Server, ServerSecrets, Tunnel
from sshvault.ssh import client as sc
from sshvault.ssh.hostkeys import fingerprint
from sshvault.ssh.tunnels import ActiveTunnel, TunnelError, port_available


def connect(ctx, alias, prompter=None):
    return sc.open_transport(ctx.target_for(ctx.vault.get(alias)), ctx.hostkeys, prompter or AutoPrompter())


def run_exec(t, cmd):
    ch = t.open_session()
    ch.exec_command(cmd)
    out = b""
    while True:
        d = ch.recv(4096)
        if not d:
            break
        out += d
    return out.decode()


def test_password_auth_and_first_use_hostkey(ctx, sshd):
    add_server(ctx, sshd)
    p = AutoPrompter()
    t = connect(ctx, "box", p)
    assert "auth=password" in run_exec(t, "whoami")
    assert p.asked[0] == ("new", fingerprint(sshd.host_key))
    sc.close_transport(t)
    p2 = AutoPrompter()
    connect(ctx, "box", p2).close()
    assert p2.asked == []                      # trusted now


def test_hostkey_declined_and_mismatch_rejected(ctx, sshd):
    add_server(ctx, sshd)
    with pytest.raises(sc.HostKeyRejected):
        connect(ctx, "box", AutoPrompter(accept_new=False))
    connect(ctx, "box").close()
    sshd.rotate_host_key()
    p = AutoPrompter()
    with pytest.raises(sc.HostKeyRejected, match="changed"):
        connect(ctx, "box", p)
    assert p.asked[0][0] == "changed"
    connect(ctx, "box", AutoPrompter(accept_changed=True)).close()   # explicit replacement
    connect(ctx, "box", AutoPrompter(accept_new=False)).close()      # new key now trusted


def test_strict_policy_requires_known_key(ctx, sshd):
    from sshvault.core.models import ServerOptions
    add_server(ctx, sshd, options=ServerOptions(host_key_policy="strict"))
    with pytest.raises(sc.HostKeyRejected, match="strict"):
        connect(ctx, "box")


def test_wrong_password(ctx, sshd):
    add_server(ctx, sshd, secret=b"nope")
    with pytest.raises(sc.AuthFailed):
        connect(ctx, "box")


def test_key_auth_with_and_without_passphrase(ctx, sshd, tmp_path):
    k = paramiko.RSAKey.generate(2048)
    sshd.keys.append(k)
    plain, enc = tmp_path / "a.pem", tmp_path / "b.pem"
    k.write_private_key_file(str(plain))
    k.write_private_key_file(str(enc), password="kp-secret")
    add_server(ctx, sshd, "k1", "KEY", plain.read_bytes())
    s = Server(alias="k2", name="k2", host="127.0.0.1", port=sshd.port, username=USER, auth_type="KEY")
    ctx.vault.add_server(s, ServerSecrets(secret=enc.read_bytes(), key_passphrase="kp-secret"))
    assert "publickey" in run_exec(connect(ctx, "k1"), "x")
    assert "publickey" in run_exec(connect(ctx, "k2"), "x")
    # passphrase not stored -> asked
    s3 = Server(alias="k3", name="k3", host="127.0.0.1", port=sshd.port, username=USER, auth_type="KEY")
    ctx.vault.add_server(s3, ServerSecrets(secret=enc.read_bytes()))
    p = AutoPrompter(answers=["kp-secret"])
    assert "publickey" in run_exec(connect(ctx, "k3", p), "x")
    assert any(a[0] == "secret" for a in p.asked)


def test_interactive_auth(ctx, sshd):
    add_server(ctx, sshd, "ia", "INTERACTIVE", b"")
    p = AutoPrompter(answers=[PASSWORD])
    assert "keyboard-interactive" in run_exec(connect(ctx, "ia", p), "x")


def test_unreachable_and_retry(ctx):
    s = Server(alias="dead", name="dead", host="127.0.0.1", port=1, username="u")
    ctx.vault.add_server(s, ServerSecrets(secret=b"x"))
    ctx.settings.retries = 1
    t0 = time.time()
    with pytest.raises(sc.ConnectFailed):
        connect(ctx, "dead")
    assert time.time() - t0 >= 1.5             # one retry with back-off


def test_jump_host(ctx, sshd):
    from sshvault.core.models import ServerOptions
    add_server(ctx, sshd, "bastion")
    add_server(ctx, sshd, "inner", options=ServerOptions(jump_alias="bastion"))
    t = connect(ctx, "inner")
    assert "auth=password" in run_exec(t, "x")
    assert ("127.0.0.1", sshd.port) in sshd.direct
    sc.close_transport(t)


def test_shell_pty_resize_and_env(ctx, sshd):
    add_server(ctx, sshd)
    t = connect(ctx, "box")
    ch = t.open_session()
    ch.set_environment_variable("APP_ENV", "test")
    ch.get_pty("xterm-256color", 100, 30)
    ch.invoke_shell()
    time.sleep(0.2)
    ch.resize_pty(120, 40)
    ch.send(b"size\r")
    time.sleep(0.3)
    out = ch.recv(65536).decode()
    assert "welcome" in out and "120x40" in out
    assert sshd.env.get("APP_ENV") == "test"
    t.close()


def test_sftp_transfer(ctx, sshd, tmp_path):
    add_server(ctx, sshd)
    t = connect(ctx, "box")
    sftp = paramiko.SFTPClient.from_transport(t)
    src = tmp_path / "up.bin"
    src.write_bytes(b"x" * 300_000)
    seen = []
    sftp.put(str(src), "/up.bin", callback=lambda a, b: seen.append(a))
    assert (sshd.root / "up.bin").stat().st_size == 300_000 and seen[-1] == 300_000
    sftp.mkdir("/dir")
    sftp.rename("/up.bin", "/dir/moved.bin")
    sftp.get("/dir/moved.bin", str(tmp_path / "down.bin"))
    assert (tmp_path / "down.bin").read_bytes() == src.read_bytes()
    assert [a.filename for a in sftp.listdir_attr("/dir")] == ["moved.bin"]
    sftp.remove("/dir/moved.bin")
    sftp.rmdir("/dir")
    t.close()


def _echo_server():
    ls = socket.socket()
    ls.bind(("127.0.0.1", 0))
    ls.listen(5)

    def loop():
        while True:
            try:
                c, _ = ls.accept()
            except OSError:
                return
            d = c.recv(100)
            c.sendall(b"echo:" + d)
            c.close()
    threading.Thread(target=loop, daemon=True).start()
    return ls


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_local_and_dynamic_forward(ctx, sshd):
    add_server(ctx, sshd)
    echo = _echo_server()
    t = connect(ctx, "box")
    lp = _free_port()
    tun = ActiveTunnel(Tunnel(server_id=1, kind="L", bind_port=lp, dest_host="127.0.0.1",
                              dest_port=echo.getsockname()[1]), t)
    tun.start()
    assert not port_available("127.0.0.1", lp)
    with pytest.raises(TunnelError):           # port in use
        ActiveTunnel(Tunnel(server_id=1, kind="L", bind_port=lp, dest_host="x", dest_port=1), t).start()
    with socket.create_connection(("127.0.0.1", lp)) as c:
        c.sendall(b"hi")
        assert c.recv(100) == b"echo:hi"
    dp = _free_port()
    socks = ActiveTunnel(Tunnel(server_id=1, kind="D", bind_port=dp), t)
    socks.start()
    with socket.create_connection(("127.0.0.1", dp)) as c:
        c.sendall(b"\x05\x01\x00")
        assert c.recv(2) == b"\x05\x00"
        c.sendall(b"\x05\x01\x00\x03" + bytes([9]) + b"127.0.0.1" + echo.getsockname()[1].to_bytes(2, "big"))
        assert c.recv(10)[:2] == b"\x05\x00"
        c.sendall(b"yo")
        assert c.recv(100) == b"echo:yo"
    tun.stop(); socks.stop()
    assert port_available("127.0.0.1", lp)
    t.close()


def test_remote_forward(ctx, sshd):
    add_server(ctx, sshd)
    echo = _echo_server()
    t = connect(ctx, "box")
    tun = ActiveTunnel(Tunnel(server_id=1, kind="R", bind_host="127.0.0.1", bind_port=9000, dest_host="127.0.0.1",
                              dest_port=echo.getsockname()[1]), t)
    tun.start()
    addr, port, real = sshd.remote_forwards[0]
    assert port == 9000
    with socket.create_connection(("127.0.0.1", real)) as c:
        c.sendall(b"rf")
        assert c.recv(100) == b"echo:rf"
    tun.stop()
    t.close()


# ----------------------------------------------------------- ssh.exe path
def _external(ctx, alias, capfd, extra=("whoami",)):
    from sshvault.ssh import external
    s = ctx.vault.get(alias)
    tgt = ctx.target_for(s)
    rc = external.run(s, tgt.secrets, ctx.known_hosts_path, 10, 0, [], list(extra),
                      (tgt.jump.server, tgt.jump.secrets) if tgt.jump else None)
    return rc, capfd.readouterr()


def _trust(ctx, sshd):
    ctx.hostkeys.trust("127.0.0.1", sshd.port, sshd.host_key)


def test_external_password_via_askpass(ctx, sshd, capfd):
    add_server(ctx, sshd)
    _trust(ctx, sshd)
    rc, out = _external(ctx, "box", capfd)
    assert rc == 0 and "auth=password" in out.out


def test_external_key_via_private_agent_no_disk(ctx, sshd, client_key, capfd, tmp_path):
    import tempfile
    add_server(ctx, sshd, "kb", "KEY", client_key.read_bytes())
    _trust(ctx, sshd)
    before = set(Path(tempfile.gettempdir()).iterdir())
    rc, out = _external(ctx, "kb", capfd)
    assert rc == 0 and "auth=publickey" in out.out
    new = set(Path(tempfile.gettempdir()).iterdir()) - before
    assert not [p for p in new if "sshvault" in p.name.lower() or "sshmgr" in p.name.lower()]


def test_external_changed_hostkey_refused(ctx, sshd, capfd):
    add_server(ctx, sshd)
    _trust(ctx, sshd)
    sshd.rotate_host_key()
    rc, out = _external(ctx, "box", capfd)
    assert rc == 255 and "REMOTE HOST IDENTIFICATION HAS CHANGED" in out.err


def test_agent_rejects_foreign_process(client_key):
    """Only the ssh.exe we started may use the private agent pipe."""
    import struct
    from sshvault.ssh.agent import PipeAgent
    a = PipeAgent([paramiko.RSAKey(filename=str(client_key))])
    path = a.start()
    try:
        with open(path, "r+b", buffering=0) as f:      # this test process is not allowed
            f.write(struct.pack(">I", 1) + bytes([11]))
            assert f.read(4) == b""
    finally:
        a.stop()
