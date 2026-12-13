"""Open authenticated paramiko transports (integrated terminal, SFTP and tunnels).

The UI provides a `Prompter` so this module stays free of Qt: it is called from worker threads and may
block while the user answers (host key confirmation, passphrase, keyboard-interactive prompts).
"""
from __future__ import annotations

import io
import socket
import time
from dataclasses import dataclass, field
from typing import Callable, Protocol

import paramiko

from ..core.models import AUTH_AGENT, AUTH_INTERACTIVE, AUTH_KEY, AUTH_PASSWORD, Server, ServerSecrets
from .hostkeys import HostKeyStore, HostKeyStoreError, fingerprint


# Obsolete algorithms paramiko still offers. A server that only supports these is refused instead of silently
# downgrading (OpenSSH's own client dropped them years ago). Use the external ssh.exe for such legacy systems.
DISABLED_ALGORITHMS = {
    "ciphers": ["3des-cbc", "aes128-cbc", "aes192-cbc", "aes256-cbc"],
    "macs": ["hmac-md5", "hmac-md5-96", "hmac-sha1-96"],
}


class SSHVaultError(Exception):
    """Base for errors shown to the user as-is."""


class HostKeyRejected(SSHVaultError):
    pass


class AuthFailed(SSHVaultError):
    pass


class ConnectFailed(SSHVaultError):
    pass


class Prompter(Protocol):
    def confirm_host_key(self, server: Server, key_type: str, fp: str) -> bool: ...
    def host_key_changed(self, server: Server, key_type: str, new_fp: str, old: list[str]) -> bool: ...
    def ask_secret(self, title: str, prompt: str, echo: bool = False) -> str | None: ...


@dataclass
class Target:
    server: Server
    secrets: ServerSecrets
    timeout: int = 10
    keepalive: int = 30
    retries: int = 1
    jump: "Target | None" = None
    extra: dict = field(default_factory=dict)
    cancelled: Callable[[], bool] | None = None

    def check_cancelled(self):
        if self.cancelled is not None and self.cancelled():
            raise SSHVaultError("Connection cancelled.")


def load_private_key(data: bytes, passphrase: str | None = None) -> paramiko.PKey:
    text = data.decode("utf-8", "replace")
    last: Exception | None = None
    for cls in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
        try:
            return cls.from_private_key(io.StringIO(text), password=passphrase or None)
        except paramiko.PasswordRequiredException:
            raise
        except (paramiko.SSHException, ValueError, TypeError) as e:
            last = e
    if passphrase and last and "decrypt" in str(last).lower():
        raise paramiko.PasswordRequiredException("Wrong key passphrase")
    raise SSHVaultError(f"This private key format is not supported ({last}).")


def key_needs_passphrase(data: bytes) -> bool:
    try:
        load_private_key(data, None)
        return False
    except paramiko.PasswordRequiredException:
        return True
    except SSHVaultError:
        return False


def _verify_host_key(t: paramiko.Transport, tgt: Target, store: HostKeyStore, ui: Prompter) -> None:
    s = tgt.server
    key = t.get_remote_server_key()
    try:
        state, old = store.check(s.host, s.port, key)
    except HostKeyStoreError as e:
        raise HostKeyRejected(f"Trusted host keys could not be read, so {s.host} cannot be verified ({e}).") from None
    fp = fingerprint(key)
    if state == "trusted":
        return
    if state == "unknown":
        if s.options.host_key_policy == "strict":
            raise HostKeyRejected(f"{s.host} is not in your trusted host keys and this server requires a trusted "
                                  f"key (strict mode). Fingerprint: {fp}")
        if not ui.confirm_host_key(s, key.get_name(), fp):
            raise HostKeyRejected("Connection cancelled: host key not trusted.")
        tgt.check_cancelled()
        try:
            store.trust(s.host, s.port, key)
        except HostKeyStoreError as e:
            raise HostKeyRejected(f"The trusted host key could not be saved ({e}).") from None
        tgt.extra["hostkey_trusted"] = fp
        return
    tgt.extra["hostkey_mismatch"] = fp
    if not ui.host_key_changed(s, key.get_name(), fp, old):
        raise HostKeyRejected(f"The host key for {s.host} has changed. The connection was blocked because this can "
                              f"mean someone is intercepting it. New fingerprint: {fp}")
    tgt.check_cancelled()
    try:
        store.trust(s.host, s.port, key, replace=True)
    except HostKeyStoreError as e:
        raise HostKeyRejected(f"The trusted host key could not be saved ({e}).") from None


def _kbd_handler(answers: list[str], ui: Prompter, tgt: Target):
    server = tgt.server
    def handler(title, instructions, prompts):
        out = []
        for text, echo in prompts:
            tgt.check_cancelled()
            if answers and "pass" in text.lower():
                out.append(answers.pop(0))
                continue
            v = ui.ask_secret(title or f"{server.target}", (instructions + "\n" if instructions else "") + text, echo)
            if v is None:
                raise AuthFailed("Sign-in cancelled.")
            tgt.check_cancelled()
            out.append(v)
        return out
    return handler


def _authenticate(t: paramiko.Transport, tgt: Target, ui: Prompter) -> None:
    s, sec = tgt.server, tgt.secrets
    user = s.username
    remaining: list[str] = []
    try:
        if s.auth_type == AUTH_PASSWORD:
            pw = sec.secret.decode("utf-8")
            try:
                tgt.check_cancelled()
                remaining = t.auth_password(user, pw) or []
            except paramiko.BadAuthenticationType as e:
                if "keyboard-interactive" not in e.allowed_types:
                    raise AuthFailed(f"The server does not accept passwords (it allows: {', '.join(e.allowed_types)}).")
                remaining = t.auth_interactive(user, _kbd_handler([pw], ui, tgt)) or []
        elif s.auth_type == AUTH_KEY:
            passphrase = sec.key_passphrase or None
            try:
                pkey = load_private_key(sec.secret, passphrase)
            except paramiko.PasswordRequiredException:
                passphrase = ui.ask_secret("Key passphrase", f"Passphrase for the private key of {s.name}:")
                if passphrase is None:
                    raise AuthFailed("Sign-in cancelled.")
                try:
                    pkey = load_private_key(sec.secret, passphrase)
                except paramiko.PasswordRequiredException:
                    raise AuthFailed("Wrong key passphrase.") from None
            tgt.check_cancelled()
            remaining = t.auth_publickey(user, pkey) or []
        elif s.auth_type == AUTH_AGENT:
            agent = paramiko.Agent()
            keys = agent.get_keys()
            if not keys:
                raise AuthFailed("The SSH agent has no keys. Start the OpenSSH Authentication Agent and add a key, "
                                 "or choose another sign-in method.")
            for k in keys:
                tgt.check_cancelled()
                try:
                    remaining = t.auth_publickey(user, k) or []
                    if t.is_authenticated() or remaining:
                        break
                except paramiko.AuthenticationException:
                    continue
        elif s.auth_type == AUTH_INTERACTIVE:
            try:
                remaining = t.auth_interactive(user, _kbd_handler([], ui, tgt)) or []
            except paramiko.BadAuthenticationType as e:
                if "password" not in e.allowed_types:
                    raise AuthFailed(f"The server does not allow interactive sign-in ({', '.join(e.allowed_types)}).")
                pw = ui.ask_secret(s.name, f"Password for {s.target}:")
                if pw is None:
                    raise AuthFailed("Sign-in cancelled.")
                tgt.check_cancelled()
                remaining = t.auth_password(user, pw) or []
        # Second factor (e.g. key + OTP)
        if not t.is_authenticated() and "keyboard-interactive" in remaining:
            t.auth_interactive(user, _kbd_handler([], ui, tgt))
    except paramiko.AuthenticationException as e:
        raise AuthFailed(f"Sign-in to {s.target} was rejected. Check the username, password or key. ({e})") from None
    if not t.is_authenticated():
        raise AuthFailed(f"Sign-in to {s.target} did not complete.")


def _open_once(tgt: Target, store: HostKeyStore, ui: Prompter) -> paramiko.Transport:
    s = tgt.server
    jump_t = None
    try:
        if tgt.jump is not None:
            jump_t = open_transport(tgt.jump, store, ui)
            try:
                sock = jump_t.open_channel("direct-tcpip", (s.host, s.port), ("127.0.0.1", 0), timeout=tgt.timeout)
            except Exception:
                close_transport(jump_t)
                raise
        else:
            sock = socket.create_connection((s.host, s.port), timeout=tgt.timeout)
    except socket.timeout:
        raise ConnectFailed(f"{s.host}:{s.port} did not answer within {tgt.timeout} seconds.") from None
    except socket.gaierror:
        raise ConnectFailed(f"The host name '{s.host}' could not be resolved.") from None
    except OSError as e:
        raise ConnectFailed(f"Could not reach {s.host}:{s.port}: {e.strerror or e}") from None
    except paramiko.ChannelException as e:
        raise ConnectFailed(f"The jump host could not reach {s.host}:{s.port} ({e}).") from None
    t = paramiko.Transport(sock, disabled_algorithms=DISABLED_ALGORITHMS)
    t.banner_timeout = tgt.timeout
    t.auth_timeout = max(30, tgt.timeout)
    try:
        t.start_client(timeout=tgt.timeout)
        tgt.check_cancelled()
        _verify_host_key(t, tgt, store, ui)
        tgt.check_cancelled()
        if tgt.keepalive:
            t.set_keepalive(tgt.keepalive)
        _authenticate(t, tgt, ui)
        tgt.check_cancelled()
    except SSHVaultError:
        t.close()
        if jump_t:
            close_transport(jump_t)
        raise
    except (paramiko.SSHException, EOFError, OSError) as e:
        t.close()
        if jump_t:
            close_transport(jump_t)
        raise ConnectFailed(f"SSH negotiation with {s.host} failed: {e}") from None
    t.sshvault_jump = jump_t  # closed together with t (see close_transport)
    return t


def open_transport(tgt: Target, store: HostKeyStore, ui: Prompter) -> paramiko.Transport:
    attempts = 1 + max(0, tgt.retries)
    for i in range(attempts):
        tgt.check_cancelled()
        try:
            return _open_once(tgt, store, ui)
        except ConnectFailed:
            if i == attempts - 1:
                raise
            tgt.check_cancelled()
            time.sleep(min(2 * (i + 1), 5))
    raise ConnectFailed("unreachable")


def close_transport(t: paramiko.Transport | None) -> None:
    if t is None:
        return
    try:
        t.close()
    finally:
        j = getattr(t, "sshvault_jump", None)
        if j is not None:
            close_transport(j)
