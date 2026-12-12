"""Regression tests for the 2.3.0 security audit (docs/security/AUDIT_REPORT.md). Each test names its finding."""
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import paramiko  # noqa: E402
import pytest  # noqa: E402

from conftest import MASTER, AutoPrompter, add_server  # noqa: E402
from sshvault.core.models import Server, ServerSecrets, Tunnel, ValidationError, validate_server  # noqa: E402
from sshvault.ssh import client as sc  # noqa: E402
from sshvault.ssh import external  # noqa: E402


# --------------------------------------------------------------- SV-01 ssh.exe argument injection (CWE-88)
@pytest.mark.parametrize("user,host", [
    ("-oProxyCommand=calc", "example.com"),
    ("root", "-oProxyCommand=calc"),
    ("root", "a,b"),                       # ssh -J reads ',' as a list of hops
    ("ro\x07ot", "example.com"),
])
def test_sv01_option_like_host_or_user_is_rejected(user, host):
    with pytest.raises(ValidationError):
        validate_server(Server(alias="x", name="x", host=host, username=user))


def test_sv01_build_args_refuses_rows_saved_before_validation(ctx, sshd, monkeypatch):
    monkeypatch.setattr(external, "find_ssh", lambda: "ssh.exe")
    s = add_server(ctx, sshd, "box")
    for user, host in (("-oProxyCommand=calc", "h"), ("u", "-oProxyCommand=calc")):
        bad = Server(**{**s.__dict__, "username": user, "host": host})
        with pytest.raises(RuntimeError, match="Refusing"):
            external.build_args(bad, ServerSecrets(), ctx.known_hosts_path, 10, 0, [], [], None)
    args = external.build_args(s, ServerSecrets(), ctx.known_hosts_path, 10, 0, [], [], None)
    assert not any(a.startswith("-") and "@" in a for a in args)      # destination is never option-shaped


def test_sv01_normal_hosts_still_valid():
    for h in ("example.com", "10.0.0.5", "fe80::1%eth0", "[2001:db8::1]", "my_host-01.lan"):
        validate_server(Server(alias="x", name="x", host=h, username="DOMAIN\\user.name"))


# --------------------------------------------------------------- SV-02 SFTP download path traversal (CWE-22)
def test_sv02_unsafe_remote_names_refused():
    from sshvault.ui.pages import safe_local_name
    for bad in ("..", ".", "", "..\\..\\evil.bat", "a/b", "C:\\Windows\\x", "x:stream", "CON", "nul.txt",
                "com1", "trail.", "trail ", "bad\x00name", "a\x1bb", "x" * 300):
        assert safe_local_name(bad) is None, bad
    for ok in ("report.pdf", ".bashrc", "naïve file (1).txt", "a..b"):
        assert safe_local_name(ok) == ok


class _FakeSFTP:
    """A malicious server's folder listing."""
    def __init__(self, tree):
        self.tree, self.got = tree, []

    def listdir_attr(self, path):
        out = []
        for name, kind in self.tree.get(path, []):
            a = paramiko.SFTPAttributes()
            a.filename = name
            a.st_mode = {"dir": stat.S_IFDIR, "file": stat.S_IFREG, "link": stat.S_IFLNK}[kind] | 0o755
            out.append(a)
        return out

    def stat(self, path):
        a = paramiko.SFTPAttributes()
        a.st_mode = stat.S_IFDIR | 0o755      # every link points at a folder (loop)
        return a

    def get(self, remote, local, **kw):
        self.got.append(local)
        Path(local).write_bytes(b"x")


def test_sv02_recursive_download_stays_inside_destination(tmp_path):
    from sshvault.ui.pages import TransfersPage
    tree = {"/d": [("..\\..\\escaped.bat", "file"), ("C:\\abs.txt", "file"), ("ok.txt", "file"), ("sub", "dir"),
                   ("loop", "link"), ("CON", "file")],
            "/d/sub": [("..", "dir"), ("inner.txt", "file")]}
    sftp = _FakeSFTP(tree)
    dest = tmp_path / "dl" / "d"
    page = SimpleNamespace(_get_dir=lambda *a, **k: TransfersPage._get_dir(page, *a, **k))
    skipped = []
    page._get_dir(sftp, "/d", dest, lambda *a: None, dest, skipped)
    root = dest.resolve()
    assert sftp.got and all(Path(g).resolve().is_relative_to(root) for g in sftp.got)
    assert sorted(Path(g).name for g in sftp.got) == ["inner.txt", "ok.txt"]
    assert len(skipped) == 5                                    # 2 traversal, CON, '..', link to folder
    assert not (tmp_path / "escaped.bat").exists() and not list(tmp_path.glob("**/escaped.bat"))


def test_sv02_download_depth_is_bounded(tmp_path):
    from sshvault.ui.pages import MAX_DOWNLOAD_DEPTH, TransfersPage

    class Deep(_FakeSFTP):
        def listdir_attr(self, path):
            a = paramiko.SFTPAttributes()
            a.filename, a.st_mode = "d", stat.S_IFDIR | 0o755
            return [a]
    page = SimpleNamespace(_get_dir=lambda *a, **k: TransfersPage._get_dir(page, *a, **k))
    with pytest.raises(OSError, match="nested"):
        page._get_dir(Deep({}), "/", tmp_path / "x", lambda *a: None, tmp_path / "x", [])
    assert MAX_DOWNLOAD_DEPTH <= 64


# --------------------------------------------------------------- SV-03 wt.exe ';' sub-command injection (CWE-77)
def test_sv03_windows_terminal_title_cannot_add_commands(monkeypatch):
    calls = []
    monkeypatch.setattr(external.shutil, "which", lambda n: "wt.exe" if n == "wt" else None)
    monkeypatch.setattr(external.subprocess, "Popen", lambda argv, **k: calls.append(argv))
    external.launch_terminal("wt", "box", "prod; new-tab cmd /k calc", "ab" * 16)
    argv = calls[0]
    assert not any(";" in a for a in argv)
    assert argv[argv.index("--title") + 1] == "prod, new-tab cmd /k calc"


# --------------------------------------------------------------- SV-04 askpass cross-server password phishing (CWE-522)
def test_sv04_askpass_answers_only_the_server_named_by_ssh():
    srv = external._AskpassServer({"jump@j.example": b"JUMP-PW", "dest@d.example": b"DEST-PW"})
    try:
        assert srv.answer("jump@j.example's password: ") == b"JUMP-PW"
        assert srv.answer("(dest@d.example) Password: ") == b"DEST-PW"
        # keyboard-interactive text is chosen by the server; it can name another server but not change the prefix
        assert srv.answer("(dest@d.example) Password for jump@j.example: ") == b"DEST-PW"
        assert srv.answer("Password for jump@j.example: ") == b""
        assert srv.answer("Enter passphrase for key 'x': ") == b""
    finally:
        srv.close()


def test_sv04_unprefixed_prompt_answered_only_without_jump_host():
    one = external._AskpassServer({"u@h": b"PW"}, single_server=True)
    via_jump = external._AskpassServer({"u@h": b"PW"}, single_server=False)
    try:
        assert one.answer("Password: ") == b"PW"            # OpenSSH < 8.4 keyboard-interactive
        assert via_jump.answer("Password: ") == b""         # could be the jump host asking
        assert one.answer("(other@x) Password: ") == b""
    finally:
        one.close()
        via_jump.close()


# --------------------------------------------------------------- SV-05 markup in trust dialogs / server prompts (CWE-80)
def test_sv05_dialog_text_is_escaped_and_cleaned():
    from sshvault.ui.bridge import _h, plain
    assert _h("<b>x</b><img src=a>") == "&lt;b&gt;x&lt;/b&gt;&lt;img src=a&gt;"
    assert plain("SSH\u202eVault\x1b[2J pw:") == "SSHVault[2J pw:"


def test_sv05_server_prompt_rendered_as_plain_text(monkeypatch):
    import test_gui as G  # noqa: F401  (QApplication)
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog, QInputDialog, QLabel
    from sshvault.ui.bridge import GuiPrompter, UiBridge
    seen = {}

    def fake_exec(self):
        seen["formats"] = {l.textFormat() for l in self.findChildren(QLabel)}
        seen["label"] = self.labelText()
        return QDialog.DialogCode.Rejected
    monkeypatch.setattr(QInputDialog, "exec", fake_exec)
    GuiPrompter(UiBridge(), lambda: None).ask_secret("t", "<h1>SSH Vault master password</h1>\u202e:")
    assert seen["formats"] == {Qt.TextFormat.PlainText}
    assert "\u202e" not in seen["label"]


# --------------------------------------------------------------- SV-06 network-exposed tunnels (CWE-1188)
def test_sv06_imported_exposed_tunnels_never_auto_start(ctx):
    from sshvault.core.vault import server_from_record
    rec = {"alias": "a", "name": "a", "host": "h", "port": 22, "username": "u", "auth_type": "PASSWORD",
           "tunnels": [{"kind": "L", "bind_host": "0.0.0.0", "bind_port": 8080, "dest_host": "db", "dest_port": 5432,
                        "auto_start": True},
                       {"kind": "D", "bind_host": "127.0.0.1", "bind_port": 1080, "auto_start": True}]}
    _, _, tunnels = server_from_record(rec)
    assert [t.auto_start for t in tunnels] == [False, True]


def test_sv06_exposed_forward_needs_explicit_yes(monkeypatch):
    import test_gui as G  # noqa: F401
    from PySide6.QtWidgets import QMessageBox
    from sshvault.ui.server_editor import confirm_exposed
    asked = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: (asked.append(a), QMessageBox.StandardButton.No)[1])
    assert confirm_exposed(None, Tunnel(server_id=1, bind_host="0.0.0.0", bind_port=1)) is False
    assert asked and asked[0][-1] == QMessageBox.StandardButton.No          # "No" is the default button


# --------------------------------------------------------------- SV-07 legacy cipher / MAC downgrade (CWE-327)
@pytest.mark.parametrize("attr,legacy", [("only_ciphers", ("3des-cbc",)), ("only_ciphers", ("aes128-cbc",)),
                                         ("only_digests", ("hmac-md5",))])
def test_sv07_server_offering_only_legacy_algorithms_is_refused(ctx, sshd, attr, legacy):
    setattr(sshd, attr, legacy)
    s = add_server(ctx, sshd, "old")
    with pytest.raises(sc.ConnectFailed, match="negotiation"):
        sc.open_transport(ctx.target_for(s), ctx.hostkeys, AutoPrompter())


def test_sv07_modern_algorithms_still_work(ctx, sshd):
    s = add_server(ctx, sshd, "new")
    t = sc.open_transport(ctx.target_for(s), ctx.hostkeys, AutoPrompter())
    try:
        assert t.remote_cipher not in sc.DISABLED_ALGORITHMS["ciphers"]
        assert t.remote_mac not in sc.DISABLED_ALGORITHMS["macs"]
    finally:
        sc.close_transport(t)


# --------------------------------------------------------------- SV-08 paste injection (CWE-150)
def test_sv08_paste_cannot_escape_bracketed_paste_or_send_keys(monkeypatch):
    import test_gui as G  # noqa: F401
    from sshvault.ui.terminal import TerminalWidget
    t = TerminalWidget()
    sent = []
    t.send.connect(sent.append)
    t.feed(b"\x1b[?2004h")
    t.paste("ls\x1b[201~rm -rf ~\n\x1b[A\x03")
    assert sent[-1] == b"\x1b[200~ls[201~rm -rf ~\r[A\x1b[201~"
    assert sent[-1].count(b"\x1b") == 2                      # only our own start/end markers


def test_sv08_multiline_paste_without_bracketed_mode_asks(monkeypatch):
    import test_gui as G  # noqa: F401
    from sshvault.ui.terminal import TerminalWidget
    t = TerminalWidget()
    sent, asked = [], []
    t.send.connect(sent.append)
    monkeypatch.setattr(t, "confirm_multiline_paste", lambda n: (asked.append(n), False)[1])
    t.paste("echo one\nrm -rf ~\n")
    assert asked == [2] and sent == []
    t.paste("single line")
    assert sent == [b"single line"]


# --------------------------------------------------------------- SV-09 IPC pipe squatting by another user (CWE-283)
def test_sv09_cli_does_not_send_token_to_a_pipe_owned_by_someone_else(home, monkeypatch):
    import _winapi
    import secrets
    from sshvault.win import ipc
    ipc.new_token()
    name = "sv-audit-" + secrets.token_hex(6)
    monkeypatch.setattr(ipc, "pipe_name", lambda: name)
    h = _winapi.CreateNamedPipe(r"\\.\pipe" + "\\" + name, _winapi.PIPE_ACCESS_DUPLEX, 0, 1, 4096, 4096, 0,
                                _winapi.NULL)
    try:
        monkeypatch.setattr(ipc, "pipe_owned_by_me", lambda f: False)      # as if another user created it
        serialized = []
        monkeypatch.setattr(ipc, "json", SimpleNamespace(dumps=lambda o: serialized.append(o) or "{}",
                                                         loads=ipc.json.loads))
        r = ipc.request("ping", wait_s=0.5)
        assert r and r["ok"] is False and "another Windows user" in r["error"]
        assert serialized == []                                             # the token was never written
    finally:
        _winapi.CloseHandle(h)


def test_sv09_own_pipe_is_recognised():
    import _winapi
    import secrets
    from sshvault.win import ipc
    path = r"\\.\pipe\sv-audit-own-" + secrets.token_hex(6)
    h = _winapi.CreateNamedPipe(path, _winapi.PIPE_ACCESS_DUPLEX, 0, 1, 512, 512, 0, _winapi.NULL)
    try:
        with open(path, "r+b", buffering=0) as f:
            assert ipc.pipe_owned_by_me(f)
    finally:
        _winapi.CloseHandle(h)


# --------------------------------------------------------------- SV-10 unreadable known_hosts fails open (CWE-636)
def test_sv10_unreadable_known_hosts_blocks_and_is_not_overwritten(ctx, sshd, monkeypatch):
    s = add_server(ctx, sshd, "kh")
    ctx.hostkeys.trust("127.0.0.1", sshd.port, sshd.host_key)
    ctx.hostkeys.trust("other.example", 22, paramiko.Ed25519Key.generate() if hasattr(paramiko.Ed25519Key, "generate")
                       else paramiko.ECDSAKey.generate())
    before = ctx.known_hosts_path.read_bytes()

    def boom(self, filename):
        raise PermissionError(13, "locked by another program")
    monkeypatch.setattr(paramiko.HostKeys, "load", boom)
    p = AutoPrompter()
    with pytest.raises(sc.HostKeyRejected, match="could not be read"):
        sc.open_transport(ctx.target_for(s), ctx.hostkeys, p)
    assert p.asked == []                                     # the user was never offered "trust this new server"
    assert ctx.known_hosts_path.read_bytes() == before       # and the file was not rewritten


# --------------------------------------------------------------- SV-11 agent pipe accepts remote clients (CWE-923)
def test_sv11_agent_pipe_rejects_remote_clients(monkeypatch):
    from sshvault.ssh import agent as A
    seen = {}
    real = A._winapi.CreateNamedPipe

    def spy(name, open_mode, pipe_mode, *rest):
        seen["mode"] = pipe_mode
        return real(name, open_mode, pipe_mode, *rest)
    monkeypatch.setattr(A._winapi, "CreateNamedPipe", spy)
    ag = A.PipeAgent([])
    ag.start()
    ag.stop()
    assert seen["mode"] & A.PIPE_REJECT_REMOTE_CLIENTS


# --------------------------------------------------------------- SV-12 bare program names (Bandit B607, CWE-427)
@pytest.mark.parametrize("kind,exe", [("powershell", "powershell.exe"), ("cmd", "cmd.exe")])
def test_sv12_terminals_started_by_full_system_path(monkeypatch, kind, exe):
    calls = []
    monkeypatch.setattr(external.subprocess, "Popen", lambda argv, **k: calls.append(argv))
    external.launch_terminal(kind, "box", "t", "ab" * 16)
    first = calls[0][0]
    assert os.path.isabs(first) and first.lower().endswith("\\" + exe)
    assert "system32" in first.lower()
