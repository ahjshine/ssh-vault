"""Run the native OpenSSH client (ssh.exe) for alias commands and external terminals.

* Private keys: served from memory by a private pipe agent (agent.py); never written to disk.
* Passwords: ssh.exe asks `sv.exe` (SSH_ASKPASS) which fetches the answer from this process over a loopback
  socket protected by a random one-time HMAC key. Not on the command line, not in the environment, not on disk.
* Host keys: shared known_hosts file; first-use confirmation appears as a Windows dialog; changed keys are
  refused by ssh.exe.
"""
from __future__ import annotations

import os
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import threading
from multiprocessing.connection import Client, Listener
from pathlib import Path

from ..core.models import AUTH_AGENT, AUTH_INTERACTIVE, AUTH_KEY, AUTH_PASSWORD, Server, ServerSecrets, Tunnel
from .. import paths


def find_ssh() -> str:
    override = os.environ.get("SSHVAULT_SSH")
    if override:
        return override
    p = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "OpenSSH" / "ssh.exe"
    if p.exists():
        return str(p)
    found = shutil.which("ssh")
    if not found:
        raise RuntimeError("The Windows OpenSSH Client is not installed. Turn it on in Settings > System > "
                           "Optional features > OpenSSH Client, or use the integrated terminal.")
    return found


class _AskpassServer:
    """Answers password prompts: {'user@host': password}. Limited number of answers.

    The prompt text is partly chosen by the server (keyboard-interactive), so a password is only given to a prompt
    whose ssh-generated prefix names its own server: "user@host's password:" or "(user@host) ...". Otherwise a
    malicious jump host could ask "password for admin@other-host" and receive the other server's password.
    An unprefixed prompt (OpenSSH before 8.4) is answered only when a single server takes part (no jump host)."""

    def __init__(self, passwords: dict[str, bytes], max_answers: int = 4, single_server: bool = False):
        self.passwords = passwords
        self.single_server = single_server and len(passwords) == 1
        self.left = max_answers
        self.authkey = secrets.token_bytes(32)
        self.listener = Listener(("127.0.0.1", 0), authkey=self.authkey)
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while self.left > 0:
            try:
                conn = self.listener.accept()
            except (OSError, EOFError):
                return
            except Exception:
                continue   # failed HMAC handshake
            try:
                prompt = conn.recv_bytes(4096).decode("utf-8", "replace").lower()
                conn.send_bytes(self.answer(prompt))
                self.left -= 1
            except Exception:
                pass
            finally:
                conn.close()

    def answer(self, prompt: str) -> bytes:
        prompt = prompt.strip().lower()
        if "password" not in prompt:
            return b""
        for target, pw in self.passwords.items():
            t = target.lower()
            if prompt.startswith(f"{t}'s password") or prompt.startswith(f"({t})"):
                return pw
        if self.single_server and not prompt.startswith("(") and "'s password" not in prompt:
            return next(iter(self.passwords.values()))
        return b""

    def env(self) -> dict:
        host, port = self.listener.address
        return {"SSHVAULT_ASKPASS": "1", "SSHVAULT_ASKPASS_ADDR": f"{host}:{port}",
                "SSHVAULT_ASKPASS_KEY": self.authkey.hex()}

    def close(self):
        try:
            self.listener.close()
        except Exception:
            pass


def askpass_main(argv: list[str]) -> int:
    """Entry used when sv.exe is started by ssh.exe as SSH_ASKPASS."""
    prompt = " ".join(argv)
    low = prompt.lower()
    if "(yes/no" in low or "continue connecting" in low:
        import ctypes
        MB_YESNO, MB_ICONWARNING, MB_DEFBUTTON2, MB_TOPMOST, MB_SETFOREGROUND = 0x4, 0x30, 0x100, 0x40000, 0x10000
        text = prompt.replace("(yes/no/[fingerprint])?", "").strip()
        text += "\n\nOnly choose Yes if this fingerprint matches the one your server administrator gave you."
        r = ctypes.windll.user32.MessageBoxW(None, text, "SSH Vault - verify new server",
                                             MB_YESNO | MB_ICONWARNING | MB_DEFBUTTON2 | MB_TOPMOST | MB_SETFOREGROUND)
        sys.stdout.write("yes\n" if r == 6 else "no\n")
        return 0
    addr, key = os.environ.get("SSHVAULT_ASKPASS_ADDR"), os.environ.get("SSHVAULT_ASKPASS_KEY")
    if not addr or not key:
        return 1
    host, port = addr.rsplit(":", 1)
    try:
        c = Client((host, int(port)), authkey=bytes.fromhex(key))
        try:
            c.send_bytes(prompt.encode("utf-8"))
            ans = c.recv_bytes()
        finally:
            c.close()
    except Exception:
        return 1
    if not ans:
        print(f"ssh-vault: no stored answer for: {prompt}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(ans + b"\n")
    sys.stdout.flush()
    return 0


def _q(s: str) -> str:
    return shlex.quote(s)


def _dest(user: str, host: str) -> str:
    """'user@host' for ssh.exe, refusing anything ssh could read as an option or a list of hops."""
    from ..core.models import HOST_RE
    if not HOST_RE.match(host or "") or (user or "").startswith("-") or \
            any(ord(c) < 32 or ord(c) == 127 or c in "@ " for c in user or ""):
        raise RuntimeError(f"Refusing to start ssh.exe: the saved host or username is not valid ({host!r}). "
                           "Edit the server and save it again.")
    return f"{user}@{host}" if user else host


def build_args(s: Server, sec: ServerSecrets, known_hosts: Path, timeout: int, keepalive: int,
               tunnels: list[Tunnel], extra: list[str], jump: tuple[Server, ServerSecrets] | None) -> list[str]:
    strict = "yes" if s.options.host_key_policy == "strict" else "ask"
    args = [find_ssh(), "-p", str(s.port), "-o", f"UserKnownHostsFile={known_hosts}",
            "-o", f"StrictHostKeyChecking={strict}", "-o", f"ConnectTimeout={timeout}"]
    if keepalive:
        args += ["-o", f"ServerAliveInterval={keepalive}"]
    if s.auth_type == AUTH_PASSWORD:
        args += ["-o", "PreferredAuthentications=password,keyboard-interactive", "-o", "NumberOfPasswordPrompts=1"]
    if jump is not None:
        js = jump[0]
        args += ["-J", f"{_dest(js.username, js.host)}:{int(js.port)}"]
    for t in tunnels:
        if t.kind == "L":
            args += ["-L", f"{t.bind_host}:{t.bind_port}:{t.dest_host}:{t.dest_port}"]
        elif t.kind == "R":
            args += ["-R", f"{t.bind_host}:{t.bind_port}:{t.dest_host}:{t.dest_port}"]
        else:
            args += ["-D", f"{t.bind_host}:{t.bind_port}"]
    args.append(_dest(s.username, s.host))
    if extra:
        args += extra
    elif s.options.remote_dir or sec.post_login.strip():
        # Remote dir and post-login commands are not credentials; env vars stay integrated-terminal only.
        steps = []
        if s.options.remote_dir:
            steps.append(f"cd {_q(s.options.remote_dir)}")
        steps += [l.strip() for l in sec.post_login.splitlines() if l.strip()]
        args += ["-t", "; ".join(steps) + "; exec ${SHELL:-/bin/sh} -l"]
    return args


def run(s: Server, sec: ServerSecrets, known_hosts: Path, timeout: int = 10, keepalive: int = 30,
        tunnels: list[Tunnel] | None = None, extra: list[str] | None = None,
        jump: tuple[Server, ServerSecrets] | None = None) -> int:
    """Run ssh.exe attached to the current console. Returns its exit code."""
    from .agent import PipeAgent
    env = os.environ.copy()
    agent = ask = None
    keys = []
    passwords: dict[str, bytes] = {}
    for srv, ssec in ([jump] if jump else []) + [(s, sec)]:
        if srv.auth_type == AUTH_KEY:
            from .client import load_private_key
            keys.append(load_private_key(ssec.secret, ssec.key_passphrase or None))
        elif srv.auth_type == AUTH_PASSWORD:
            passwords[f"{srv.username}@{srv.host}"] = ssec.secret
    try:
        if keys:
            agent = PipeAgent(keys)
            env["SSH_AUTH_SOCK"] = agent.start()
        if s.auth_type != AUTH_INTERACTIVE:
            askpass = paths.cli_command()
            if len(askpass) != 1:
                raise RuntimeError("The sv launcher is required for OpenSSH prompts. Install SSH Vault with pip or use the packaged build.")
            ask = _AskpassServer(passwords, single_server=jump is None)
            env.update(ask.env())
            env["SSH_ASKPASS"] = askpass[0]
            env["SSH_ASKPASS_REQUIRE"] = "force"
            env.setdefault("DISPLAY", "sshvault:0")
        args = build_args(s, sec, known_hosts, timeout, keepalive, tunnels or [], list(extra or []), jump)
        if os.environ.get("SSHVAULT_DEBUG"):
            print("[sv] " + subprocess.list2cmdline(args), file=sys.stderr)
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            proc = subprocess.Popen(args, env=env)
            if agent:
                agent.allow(proc.pid)
            return proc.wait()
        finally:
            signal.signal(signal.SIGINT, old)
    finally:
        if agent:
            agent.stop()
        if ask:
            ask.close()


# ------------------------------------------------------------ external terminals
TERMINALS = {"wt": "Windows Terminal", "powershell": "PowerShell", "cmd": "Command Prompt", "gitbash": "Git Bash",
             "custom": "Custom"}


def system_exe(name: str) -> str:
    """Full path of a Windows program in System32. A bare name is looked up in the current folder first by
    CreateProcess, so a planted powershell.exe / cmd.exe there would run instead."""
    root = Path(os.environ.get("SystemRoot") or r"C:\Windows")
    p = root / "System32" / ("WindowsPowerShell\\v1.0\\powershell.exe" if name == "powershell.exe" else name)
    return str(p) if p.exists() else name


def git_bash_exe() -> str | None:
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            for p in (Path(base) / "Git" / "bin" / "bash.exe", Path(base) / "Programs" / "Git" / "bin" / "bash.exe"):
                if p.exists():
                    return str(p)
    return None


def available_terminals() -> dict[str, bool]:
    return {"wt": shutil.which("wt") is not None, "powershell": True, "cmd": True,
            "gitbash": git_bash_exe() is not None, "custom": True}


def launch_terminal(kind: str, alias: str, title: str, ticket: str, custom: str = "") -> None:
    """Open a new terminal window running `sv connect <alias>`. The ticket is a one-time capability the
    running app honours instead of asking for confirmation; it is not a credential."""
    cmd = paths.cli_command() + ["connect", alias, "--ticket", ticket, "--pause-on-error"]
    line = subprocess.list2cmdline(cmd)
    new_console = subprocess.CREATE_NEW_CONSOLE
    if kind == "wt" and shutil.which("wt"):
        # wt.exe splits its whole command line on ';' into sub-commands, even inside quotes: drop it, or a
        # server name such as "x; new-tab calc" would start another program.
        safe_title = "".join(c for c in title if c.isprintable()).replace(";", ",")
        subprocess.Popen([shutil.which("wt"), "-w", "0", "new-tab", "--title", safe_title, "--"] + cmd)
    elif kind == "powershell":
        ps = " ".join("'" + c.replace("'", "''") + "'" for c in cmd)
        subprocess.Popen([system_exe("powershell.exe"), "-NoLogo", "-NoExit", "-Command", "& " + ps], creationflags=new_console)
    elif kind == "gitbash" and git_bash_exe():
        sh = " ".join(shlex.quote(c.replace("\\", "/")) for c in cmd)
        subprocess.Popen([git_bash_exe(), "-l", "-c", sh], creationflags=new_console)
    elif kind == "custom" and custom.strip():
        argv = shlex.split(custom.replace("{command}", line).replace("{alias}", alias), posix=False)
        subprocess.Popen(argv, creationflags=new_console)
    else:
        subprocess.Popen([system_exe("cmd.exe"), "/k", line], creationflags=new_console)
