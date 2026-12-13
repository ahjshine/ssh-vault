"""Plain data models shared by the vault, SSH engine, UI and CLI."""
from __future__ import annotations

import ipaddress
import re
from dataclasses import asdict, dataclass, field, fields

AUTH_PASSWORD = "PASSWORD"
AUTH_KEY = "KEY"
AUTH_AGENT = "AGENT"
AUTH_INTERACTIVE = "INTERACTIVE"
AUTH_TYPES = (AUTH_PASSWORD, AUTH_KEY, AUTH_AGENT, AUTH_INTERACTIVE)
AUTH_LABELS = {AUTH_PASSWORD: "Password", AUTH_KEY: "Private key", AUTH_AGENT: "SSH agent",
               AUTH_INTERACTIVE: "Ask every time"}

ALIAS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
# Host names / IPv4 / IPv6 (with optional [brackets] and %zone). No leading '-', so ssh.exe can never read a host
# or user as an option (e.g. "-oProxyCommand=..."), and no ',' (ssh -J treats it as a list of hops).
HOST_RE = re.compile(r"^[\w.:%\[\]][\w.:%\[\]-]{0,252}$")
RESERVED_ALIASES = {
    "ssh", "scp", "sftp", "sv", "ssh-mgr", "sshvault", "ssh-keygen", "ssh-agent", "ssh-add", "cmd",
    "powershell", "pwsh", "bash", "sh", "git", "python", "py", "pip", "start", "exit", "dir", "cd", "cls",
    "echo", "set", "help", "where", "type", "copy", "del", "move", "ren", "notepad", "explorer", "wt", "con",
    "prn", "aux", "nul", "com1", "com2", "com3", "com4", "lpt1", "lpt2", "lpt3",
}
TUNNEL_KINDS = {"L": "Local", "R": "Remote", "D": "Dynamic (SOCKS)"}


class ValidationError(ValueError):
    pass


@dataclass
class ServerOptions:
    """Non-secret per-server settings. None means 'use the global default'."""
    connect_timeout: int | None = None
    keepalive: int | None = None
    retries: int | None = None
    connection_method: str | None = None   # integrated | external
    external_terminal: str | None = None   # wt | powershell | cmd | gitbash | custom
    integrated_only: bool = False
    session_minutes: int | None = None
    remote_dir: str = ""
    jump_alias: str = ""
    host_key_policy: str = "confirm"        # confirm (ask on first use) | strict (must be trusted already)
    terminal_font_size: int | None = None

    @classmethod
    def from_dict(cls, d: dict | None) -> "ServerOptions":
        d = d or {}
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ServerSecrets:
    """Encrypted at rest. `secret` is the password or the private key file content."""
    secret: bytes = b""
    key_passphrase: str = ""
    notes: str = ""
    post_login: str = ""                   # commands run after login (integrated terminal / external)
    env: dict[str, str] = field(default_factory=dict)

    def extra_dict(self) -> dict:
        return {"key_passphrase": self.key_passphrase, "notes": self.notes, "post_login": self.post_login,
                "env": self.env}


@dataclass
class Server:
    alias: str
    name: str
    host: str
    port: int = 22
    username: str = ""
    auth_type: str = AUTH_PASSWORD
    description: str = ""
    environment: str = ""
    tags: list[str] = field(default_factory=list)
    color: str = ""
    favorite: bool = False
    options: ServerOptions = field(default_factory=ServerOptions)
    key_filename: str | None = None
    id: int | None = None
    created_at: str = ""
    updated_at: str = ""
    last_connected: str | None = None
    connect_count: int = 0

    @property
    def target(self) -> str:
        return f"{self.username}@{self.host}" + ("" if self.port == 22 else f":{self.port}")

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in ("prod", "production", "live")

    def matches(self, q: str) -> bool:
        q = q.lower().strip()
        if not q:
            return True
        hay = " ".join([self.alias, self.name, self.host, self.username, self.environment, self.description,
                        " ".join(self.tags)]).lower()
        return all(part in hay for part in q.split())


@dataclass
class Tunnel:
    server_id: int
    kind: str = "L"
    bind_host: str = "127.0.0.1"
    bind_port: int = 0
    dest_host: str = "127.0.0.1"
    dest_port: int = 0
    name: str = ""
    auto_start: bool = False
    id: int | None = None

    def describe(self) -> str:
        if self.kind == "D":
            return f"SOCKS {self.bind_host}:{self.bind_port}"
        arrow = "→" if self.kind == "L" else "←"
        return f"{self.bind_host}:{self.bind_port} {arrow} {self.dest_host}:{self.dest_port}"

    @property
    def exposes_network(self) -> bool:
        return not is_loopback(self.bind_host)


def is_loopback(host: str) -> bool:
    h = host.strip().lower()
    if h in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


# ------------------------------------------------------------------ validation
def validate_alias(alias: str) -> str:
    alias = (alias or "").strip()
    if not ALIAS_RE.match(alias):
        raise ValidationError("Use one word for the command: letters, digits, '-' or '_' "
                              "(up to 64 characters, starting with a letter or digit).")
    if alias.lower() in RESERVED_ALIASES:
        raise ValidationError(f"'{alias}' is a system command name. Choose another command.")
    return alias


def slug_alias(text: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "-", (text or "").strip()).strip("-_").lower()[:64]
    return s if s and s not in RESERVED_ALIASES else (s + "-srv" if s else "server")


def validate_server(s: Server) -> Server:
    s.alias = validate_alias(s.alias)
    s.name = (s.name or "").strip() or s.alias
    s.host = (s.host or "").strip()
    s.username = (s.username or "").strip()
    if not s.host or any(c.isspace() for c in s.host) or "@" in s.host:
        raise ValidationError("Enter a host name or IP address without spaces or '@'.")
    if not HOST_RE.match(s.host):
        raise ValidationError("The host name can only contain letters, digits, '.', '-', ':' and '_', "
                              "and cannot start with '-'.")
    if s.auth_type != AUTH_AGENT and not s.username:
        raise ValidationError("Enter a username, for example root or ubuntu.")
    if any(c.isspace() for c in s.username) or "@" in s.username:
        raise ValidationError("The username cannot contain spaces or '@'.")
    if s.username.startswith("-") or any(ord(c) < 32 or ord(c) == 127 for c in s.username):
        raise ValidationError("The username cannot start with '-' or contain control characters.")
    try:
        s.port = int(s.port)
    except (TypeError, ValueError):
        raise ValidationError("The port must be a number.") from None
    if not 1 <= s.port <= 65535:
        raise ValidationError("The port must be between 1 and 65535.")
    if s.auth_type not in AUTH_TYPES:
        raise ValidationError("Unknown authentication method.")
    s.tags = sorted({t.strip() for t in s.tags if t.strip()}, key=str.lower)
    s.environment = s.environment.strip()
    o = s.options
    for name, lo, hi in (("connect_timeout", 1, 300), ("keepalive", 0, 3600), ("retries", 0, 10),
                         ("terminal_font_size", 6, 48)):
        v = getattr(o, name)
        if v is not None and not lo <= int(v) <= hi:
            raise ValidationError(f"{name.replace('_', ' ').capitalize()} must be between {lo} and {hi}.")
    if type(o.integrated_only) is not bool:
        raise ValidationError("Integrated-only access must be on or off.")
    if o.session_minutes is not None and (type(o.session_minutes) is not int or not 1 <= o.session_minutes <= 1440):
        raise ValidationError("The session limit must be between 1 and 1440 minutes.")
    if o.jump_alias and o.jump_alias.lower() == s.alias.lower():
        raise ValidationError("A server cannot be its own jump host.")
    if o.host_key_policy not in ("confirm", "strict"):
        o.host_key_policy = "confirm"
    return s


def validate_private_key(data: bytes) -> bytes:
    text = data[:8192].decode("ascii", "ignore")
    if "PuTTY-User-Key-File" in text:
        raise ValidationError("This is a PuTTY .ppk key. Convert it in PuTTYgen (Conversions > Export OpenSSH key) "
                              "and import the exported file.")
    if "PRIVATE KEY" not in text:
        raise ValidationError("This file is not a private key. Choose an OpenSSH or PEM private key file.")
    return data


def validate_tunnel(t: Tunnel) -> Tunnel:
    if t.kind not in TUNNEL_KINDS:
        raise ValidationError("Choose local, remote or dynamic forwarding.")
    t.bind_host = (t.bind_host or "127.0.0.1").strip()
    for label, port in (("Listen port", t.bind_port),) + ((("Destination port", t.dest_port),) if t.kind != "D" else ()):
        if not 1 <= int(port) <= 65535:
            raise ValidationError(f"{label} must be between 1 and 65535.")
    if t.kind != "D" and not (t.dest_host or "").strip():
        raise ValidationError("Enter the destination host.")
    t.name = (t.name or "").strip() or t.describe()
    return t
