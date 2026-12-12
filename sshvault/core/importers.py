"""Parse server lists from other sources into import candidates.

A candidate is a record dict (same shape as vault.record_from) plus 'problem' (str, empty when valid).
Nothing is written here; the UI previews candidates and calls Vault.import_records().
"""
from __future__ import annotations

import base64
import csv
import io
import json
import re
from pathlib import Path

from .models import (AUTH_AGENT, AUTH_KEY, AUTH_PASSWORD, Server, ValidationError, slug_alias, validate_private_key,
                     validate_server)

FIELDS = ("name", "alias", "host", "port", "username", "password", "key_path", "environment", "tags", "description")
FIELD_LABELS = {"name": "Name", "alias": "Command", "host": "Host / IP", "port": "Port", "username": "Username",
                "password": "Password", "key_path": "Key file path", "environment": "Environment", "tags": "Tags",
                "description": "Description"}
HEADER_GUESS = {
    "name": ("name", "label", "server", "server name", "title"),
    "alias": ("alias", "command", "shortcut"),
    "host": ("host", "hostname", "ip", "ip address", "address", "server ip", "host/ip"),
    "port": ("port", "ssh port"),
    "username": ("user", "username", "login", "user name"),
    "password": ("password", "pass", "pwd", "passwd"),
    "key_path": ("key", "pem", "key file", "identityfile", "private key", "key_path", "pem file"),
    "environment": ("env", "environment", "stage"),
    "tags": ("tags", "tag", "group", "groups"),
    "description": ("description", "notes", "comment"),
}


def guess_mapping(headers: list[str]) -> dict[str, int | None]:
    norm = [h.strip().lower() for h in headers]
    out: dict[str, int | None] = {}
    for f, names in HEADER_GUESS.items():
        out[f] = next((i for i, h in enumerate(norm) if h in names), None)
    return out


def read_csv(text: str) -> tuple[list[str], list[list[str]]]:
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]
    if not rows:
        return [], []
    return rows[0], rows[1:]


def from_mapped_rows(rows: list[list[str]], mapping: dict[str, int | None]) -> list[dict]:
    out = []
    for r in rows:
        get = lambda f: (r[mapping[f]].strip() if mapping.get(f) is not None and mapping[f] < len(r) else "")  # noqa
        out.append(_candidate({f: get(f) for f in FIELDS}))
    return out


def parse_json(text: str) -> list[dict]:
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("servers") or data.get("hosts") or [data]
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        low = {k.lower(): v for k, v in item.items()}
        vals = {}
        for f, names in HEADER_GUESS.items():
            for n in (f,) + names:
                if n in low and low[n] not in (None, ""):
                    v = low[n]
                    vals[f] = ", ".join(v) if isinstance(v, list) else str(v)
                    break
        out.append(_candidate(vals))
    return out


_KV = re.compile(r"^\s*([A-Za-z][A-Za-z /_-]{0,20}?)\s*[:=]\s*(.+?)\s*$")
_USERHOST = re.compile(r"^(?:ssh\s+)?(?:-i\s+(\S+)\s+)?(?:-p\s+(\d+)\s+)?([^\s@]+)@([^\s:]+)(?::(\d+))?(?:\s+(?:-p\s+(\d+)))?(?:\s+(.*))?$")


def parse_txt(text: str) -> list[dict]:
    """Two common styles:
       * blocks of 'Key: value' lines separated by blank lines (IP:, User:, Password:, PEM: ...)
       * one server per line: 'user@host[:port] [password]', 'ssh -i key.pem user@host', 'name host user password'
    """
    out = []
    blocks = re.split(r"\n\s*\n", text.replace("\r\n", "\n"))
    for block in blocks:
        lines = [l for l in block.split("\n") if l.strip() and not l.strip().startswith("#")]
        if not lines:
            continue
        kv = [_KV.match(l) for l in lines]
        if sum(1 for m in kv if m) >= 2:
            vals: dict[str, str] = {}
            title = None
            for line, m in zip(lines, kv):
                if not m:
                    title = title or line.strip().strip("[]=-# ")
                    continue
                key = m.group(1).strip().lower()
                for f, names in HEADER_GUESS.items():
                    if key in names or key == f:
                        vals.setdefault(f, m.group(2))
                        break
            if title and "name" not in vals:
                vals["name"] = title
            out.append(_candidate(vals))
            continue
        for line in lines:
            out.append(_parse_line(line.strip()))
    return [c for c in out if c.get("host") or c.get("problem")]


def _parse_line(line: str) -> dict:
    m = _USERHOST.match(line)
    if m:
        key, p1, user, host, p2, p3, rest = m.groups()
        vals = {"username": user, "host": host, "port": p1 or p2 or p3 or "", "key_path": key or ""}
        if rest:
            vals["password"] = rest.strip()
        return _candidate(vals)
    parts = line.split()
    if len(parts) >= 3 and re.match(r"^[\w.-]+$", parts[1]):
        vals = {"name": parts[0], "host": parts[1], "username": parts[2]}
        if len(parts) >= 4:
            vals["password"] = " ".join(parts[3:])
        return _candidate(vals)
    return {"name": line[:40], "alias": "", "host": "", "problem": "Could not read this line"}


def parse_ssh_config(text: str, base_dir: Path | None = None) -> list[dict]:
    hosts: list[dict] = []
    cur: dict | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"(\S+)\s*=?\s*(.*)", line)
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2).strip().strip('"')
        if key == "host":
            names = [n for n in val.split() if not any(c in n for c in "*?!")]
            cur = {"name": names[0]} if names else None
            if cur:
                hosts.append(cur)
        elif key == "match":
            cur = None
        elif cur is not None:
            cur.setdefault(key, val)
    out = []
    for h in hosts:
        key_path = h.get("identityfile", "")
        if key_path:
            key_path = str(Path(key_path.replace("~", str(Path.home()), 1)).expanduser())
        vals = {"name": h["name"], "alias": slug_alias(h["name"]), "host": h.get("hostname", h["name"]),
                "port": h.get("port", ""), "username": h.get("user", ""), "key_path": key_path}
        c = _candidate(vals, default_auth=AUTH_AGENT)
        if h.get("proxyjump") and "," not in h["proxyjump"] and "@" not in h["proxyjump"]:
            c["options"]["jump_alias"] = slug_alias(h["proxyjump"])
        out.append(c)
    return out


def _candidate(vals: dict, default_auth: str = AUTH_PASSWORD) -> dict:
    name = (vals.get("name") or vals.get("host") or "").strip()
    rec = {"alias": (vals.get("alias") or slug_alias(name)).strip(), "name": name,
           "host": (vals.get("host") or "").strip(), "port": 22, "username": (vals.get("username") or "").strip(),
           "auth_type": default_auth, "key_filename": None, "description": vals.get("description", ""),
           "environment": (vals.get("environment") or "").strip(),
           "tags": [t.strip() for t in re.split(r"[,;]", vals.get("tags", "")) if t.strip()],
           "color": "", "favorite": False, "options": {}, "secret_b64": "", "extra": {}, "tunnels": [],
           "problem": "", "source_key_path": ""}
    try:
        if vals.get("port"):
            rec["port"] = int(str(vals["port"]).strip())
    except ValueError:
        rec["problem"] = f"Port '{vals['port']}' is not a number"
    pw = vals.get("password") or ""
    key_path = (vals.get("key_path") or "").strip().strip('"')
    if key_path:
        rec["auth_type"] = AUTH_KEY
        rec["source_key_path"] = key_path
        p = Path(key_path)
        try:
            data = validate_private_key(p.read_bytes())
            rec["secret_b64"] = base64.b64encode(data).decode()
            rec["key_filename"] = p.name
            if pw:
                rec["extra"]["key_passphrase"] = pw
        except (OSError, ValidationError) as e:
            if default_auth == AUTH_AGENT:
                rec["auth_type"] = AUTH_AGENT
            else:
                rec["problem"] = rec["problem"] or f"Key file: {e if isinstance(e, ValidationError) else 'not found'}"
    elif pw:
        rec["auth_type"] = AUTH_PASSWORD
        rec["secret_b64"] = base64.b64encode(pw.encode()).decode()
    elif default_auth == AUTH_PASSWORD:
        rec["auth_type"] = "INTERACTIVE"
    if not rec["problem"]:
        rec["problem"] = check(rec)
    return rec


def check(rec: dict) -> str:
    s = Server(alias=rec["alias"], name=rec["name"], host=rec["host"], port=rec["port"], username=rec["username"],
               auth_type=rec["auth_type"])
    try:
        validate_server(s)
    except ValidationError as e:
        return str(e)
    return ""


def detect_kind(path: Path, text: str) -> str:
    name = path.name.lower()
    if name.endswith((".vault", ".sshmgr")) or '"format": "sshvault-backup"' in text or '"sshmgr-export"' in text:
        return "backup"
    if name.endswith(".vaultdb") or name == "vault.db":
        return "snapshot"
    if name.endswith(".csv"):
        return "csv"
    if name.endswith(".json"):
        return "json"
    if name == "config" or re.search(r"(?im)^\s*host\s+\S+", text) and re.search(r"(?im)^\s*hostname\s", text):
        return "ssh_config"
    return "txt"
