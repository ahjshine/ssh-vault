"""Local IPC between the running app and the `sv` CLI / a second app instance.

Transport: a named pipe created by the app with QLocalServer.UserAccessOption (only this Windows user can
connect). Every request also carries a random token the app writes to <data>/ipc.token at start-up (the
data folder is private to the user), so an unrelated process cannot simply connect and ask for secrets.
Framing: one JSON object per line in each direction.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time
from pathlib import Path

from .. import paths


def pipe_name() -> str:
    user = (os.environ.get("USERDOMAIN", "") + "\\" + os.environ.get("USERNAME", "")).lower()
    home = str(paths.data_dir()).lower()
    return "sshvault-" + hashlib.sha256((user + "|" + home).encode()).hexdigest()[:16]


def token_path() -> Path:
    return paths.data_dir() / "ipc.token"


def new_token() -> str:
    tok = secrets.token_hex(32)
    p = token_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(tok, encoding="ascii")
    os.replace(tmp, p)
    return tok


def read_token() -> str | None:
    try:
        return token_path().read_text(encoding="ascii").strip()
    except OSError:
        return None


def _my_sid(adv, k32):
    from ctypes import wintypes
    import ctypes
    tok = wintypes.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(tok)):   # TOKEN_QUERY
        return None, None
    try:
        n = wintypes.DWORD()
        adv.GetTokenInformation(tok, 1, None, 0, ctypes.byref(n))                         # TokenUser
        buf = ctypes.create_string_buffer(n.value)
        if not adv.GetTokenInformation(tok, 1, buf, n, ctypes.byref(n)):
            return None, None
        return ctypes.c_void_p.from_buffer(buf).value, buf      # TOKEN_USER.User.Sid; keep buf alive
    finally:
        k32.CloseHandle(tok)


def pipe_owned_by_me(f) -> bool:
    """True if the pipe we opened was created by this Windows user (or by an elevated copy of it, owned by the
    Administrators group). Pipe names are global, so another user on this PC could create ours first and wait
    for `sv` to send it the token and accept made-up connection details."""
    import ctypes
    import msvcrt
    from ctypes import wintypes
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv.GetSecurityInfo.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                                    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    adv.EqualSid.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    adv.IsWellKnownSid.argtypes = [ctypes.c_void_p, ctypes.c_int]
    adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    adv.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                        ctypes.POINTER(wintypes.DWORD)]
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    owner, sd = ctypes.c_void_p(), ctypes.c_void_p()
    h = msvcrt.get_osfhandle(f.fileno())
    if adv.GetSecurityInfo(h, 6, 1, ctypes.byref(owner), None, None, None, ctypes.byref(sd)) != 0:
        return False        # SE_KERNEL_OBJECT, OWNER_SECURITY_INFORMATION
    try:
        me, _keep = _my_sid(adv, k32)
        if not me or not owner.value:
            return False
        return bool(adv.EqualSid(owner, me)) or bool(adv.IsWellKnownSid(owner, 26))  # WinBuiltinAdministratorsSid
    finally:
        k32.LocalFree(sd)


def request(op: str, wait_s: float = 2.0, **params) -> dict | None:
    """Send one request to the running app. Returns None if the app is not running."""
    token = read_token()
    if not token:
        return None
    path = r"\\.\pipe" + "\\" + pipe_name()
    deadline = time.monotonic() + wait_s
    f = None
    while f is None:
        try:
            f = open(path, "r+b", buffering=0)
        except FileNotFoundError:
            return None
        except OSError:   # all pipe instances busy
            if time.monotonic() > deadline:
                return None
            time.sleep(0.05)
    try:
        if not pipe_owned_by_me(f):
            return {"ok": False, "error": "the SSH Vault pipe belongs to another Windows user; it was not used. "
                                          "Sign out other users or restart the PC, then start SSH Vault again."}
        f.write((json.dumps({"token": token, "op": op, **params}) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = f.read(65536)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf) if buf.strip() else None
    except (OSError, ValueError):
        return None
    finally:
        f.close()
