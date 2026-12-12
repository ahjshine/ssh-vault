import os
import sys
from pathlib import Path

import paramiko
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sshd import PASSWORD, USER, TestSSHServer  # noqa: E402

MASTER = "correct horse battery"


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("SSHVAULT_HOME", str(h))
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))       # isolates legacy-vault detection
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "localappdata"))
    return h


@pytest.fixture
def ctx(home):
    from sshvault.core.context import AppContext
    c = AppContext(home)
    c.vault.initialize(MASTER)
    yield c
    c.vault.close()


@pytest.fixture
def sshd(tmp_path):
    srv = TestSSHServer(tmp_path / "sftp-root")
    yield srv
    srv.stop()


@pytest.fixture
def client_key(sshd, tmp_path):
    k = paramiko.RSAKey.generate(2048)
    sshd.keys.append(k)
    p = tmp_path / "client.pem"
    k.write_private_key_file(str(p))
    return p


class AutoPrompter:
    """Accepts first-use host keys, refuses changed keys, answers secrets from a queue."""
    def __init__(self, accept_new=True, accept_changed=False, answers=()):
        self.accept_new, self.accept_changed = accept_new, accept_changed
        self.answers = list(answers)
        self.asked = []

    def confirm_host_key(self, server, key_type, fp):
        self.asked.append(("new", fp))
        return self.accept_new

    def host_key_changed(self, server, key_type, new_fp, old):
        self.asked.append(("changed", new_fp))
        return self.accept_changed

    def ask_secret(self, title, prompt, echo=False):
        self.asked.append(("secret", prompt))
        return self.answers.pop(0) if self.answers else None


@pytest.fixture
def prompter():
    return AutoPrompter()


def add_server(ctx, sshd, alias="box", auth="PASSWORD", secret=PASSWORD.encode(), **kw):
    from sshvault.core.models import Server, ServerSecrets
    s = Server(alias=alias, name=kw.pop("name", alias), host="127.0.0.1", port=sshd.port, username=USER,
               auth_type=auth, **kw)
    return ctx.vault.add_server(s, ServerSecrets(secret=secret, **({} if "passphrase" not in kw else {})))
