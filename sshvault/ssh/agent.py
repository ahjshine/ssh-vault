"""A private, short-lived SSH agent on a random named pipe, used when ssh.exe (alias commands, external
terminals) logs in with a key stored in the vault. The decrypted key stays in this process's memory and is
never written to disk. Only the ssh.exe process we started (and its children) may talk to the pipe.

Protocol subset (draft-miller-ssh-agent): REQUEST_IDENTITIES (11) and SIGN_REQUEST (13).
"""
from __future__ import annotations

import ctypes
import secrets
import struct
import threading
from ctypes import wintypes

import _winapi
import paramiko

SSH_AGENT_FAILURE = 5
SSH2_AGENTC_REQUEST_IDENTITIES = 11
SSH2_AGENT_IDENTITIES_ANSWER = 12
SSH2_AGENTC_SIGN_REQUEST = 13
SSH2_AGENT_SIGN_RESPONSE = 14
SSH_AGENT_RSA_SHA2_256 = 2
SSH_AGENT_RSA_SHA2_512 = 4

FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
ERROR_PIPE_CONNECTED = 535

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.GetNamedPipeClientProcessId.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)]
_k32.GetNamedPipeClientProcessId.restype = wintypes.BOOL


def _client_pid(handle) -> int:
    pid = wintypes.ULONG(0)
    if not _k32.GetNamedPipeClientProcessId(handle, ctypes.byref(pid)):
        return -1
    return pid.value


class _PROCESSENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_char * 260)]


_k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.Process32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32)]
_k32.Process32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32)]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]


def _parent_pids(pid: int, depth: int = 4) -> list[int]:
    """pid followed by its ancestors, so helpers started by our ssh.exe are accepted too."""
    out = [pid]
    snap = _k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return out
    parents: dict[int, int] = {}
    try:
        e = _PROCESSENTRY32()
        e.dwSize = ctypes.sizeof(e)
        ok = _k32.Process32First(snap, ctypes.byref(e))
        while ok:
            parents[e.th32ProcessID] = e.th32ParentProcessID
            ok = _k32.Process32Next(snap, ctypes.byref(e))
    finally:
        _k32.CloseHandle(snap)
    cur = pid
    for _ in range(depth):
        cur = parents.get(cur, 0)
        if not cur:
            break
        out.append(cur)
    return out


class PipeAgent:
    def __init__(self, keys: list[paramiko.PKey]):
        self.keys = keys
        self.path = r"\\.\pipe\sshvault-agent-" + secrets.token_hex(16)
        self.allowed_pids: set[int] = set()
        self._stop = False
        self._next = None
        self._thread: threading.Thread | None = None

    def _create(self, first: bool):
        return _winapi.CreateNamedPipe(
            self.path, _winapi.PIPE_ACCESS_DUPLEX | (FILE_FLAG_FIRST_PIPE_INSTANCE if first else 0),
            PIPE_REJECT_REMOTE_CLIENTS,  # byte mode, blocking; local clients only
            _winapi.PIPE_UNLIMITED_INSTANCES, 65536, 65536, 0, _winapi.NULL)

    def start(self) -> str:
        self._next = self._create(first=True)
        self._thread = threading.Thread(target=self._serve, daemon=True, name="sshvault-agent")
        self._thread.start()
        return self.path

    def allow(self, pid: int) -> None:
        self.allowed_pids.add(pid)

    def stop(self) -> None:
        self._stop = True
        try:   # unblock ConnectNamedPipe
            with open(self.path, "r+b", buffering=0):
                pass
        except OSError:
            pass

    def _serve(self):
        while not self._stop:
            h = self._next
            try:
                _winapi.ConnectNamedPipe(h, False)
            except OSError as e:
                if getattr(e, "winerror", None) != ERROR_PIPE_CONNECTED:
                    _winapi.CloseHandle(h)
                    if self._stop:
                        return
                    self._next = self._create(first=False)
                    continue
            if self._stop:
                _winapi.CloseHandle(h)
                return
            self._next = self._create(first=False)
            threading.Thread(target=self._client, args=(h,), daemon=True).start()

    def _authorized(self, h) -> bool:
        if not self.allowed_pids:
            return False
        pid = _client_pid(h)
        return any(p in self.allowed_pids for p in _parent_pids(pid))

    def _client(self, h):
        try:
            if not self._authorized(h):
                return
            while True:
                hdr = self._read(h, 4)
                if hdr is None:
                    return
                (n,) = struct.unpack(">I", hdr)
                if n > 256 * 1024:
                    return
                body = self._read(h, n)
                if body is None:
                    return
                resp = self.handle(body)
                _winapi.WriteFile(h, struct.pack(">I", len(resp)) + resp)
        except OSError:
            pass
        finally:
            _winapi.CloseHandle(h)

    @staticmethod
    def _read(h, n: int) -> bytes | None:
        buf = b""
        while len(buf) < n:
            data, _err = _winapi.ReadFile(h, n - len(buf))
            if not data:
                return None
            buf += data
        return buf

    def handle(self, body: bytes) -> bytes:
        m = paramiko.Message(body)
        t = m.get_byte()[0]
        r = paramiko.Message()
        if t == SSH2_AGENTC_REQUEST_IDENTITIES:
            r.add_byte(bytes([SSH2_AGENT_IDENTITIES_ANSWER]))
            r.add_int(len(self.keys))
            for k in self.keys:
                r.add_string(k.asbytes())
                r.add_string("ssh-vault")
            return r.asbytes()
        if t == SSH2_AGENTC_SIGN_REQUEST:
            blob, data, flags = m.get_binary(), m.get_binary(), m.get_int()
            key = next((k for k in self.keys if k.asbytes() == blob), None)
            if key is not None:
                alg = None
                if key.get_name() == "ssh-rsa":
                    alg = ("rsa-sha2-512" if flags & SSH_AGENT_RSA_SHA2_512 else
                           "rsa-sha2-256" if flags & SSH_AGENT_RSA_SHA2_256 else "ssh-rsa")
                sig = key.sign_ssh_data(data, alg) if alg else key.sign_ssh_data(data)
                r.add_byte(bytes([SSH2_AGENT_SIGN_RESPONSE]))
                r.add_string(sig.asbytes())
                return r.asbytes()
        r.add_byte(bytes([SSH_AGENT_FAILURE]))
        return r.asbytes()
