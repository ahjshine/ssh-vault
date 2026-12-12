"""Crypto primitives: Argon2id, AES-256-GCM, Windows DPAPI, best-effort zeroization.

The `cryptography` package is imported on first use (unlock, encrypt, decrypt), not at startup: a locked vault
sitting in the tray never needs it.
"""
from __future__ import annotations

import ctypes
import hashlib
import hmac
import os
import sys
from ctypes import wintypes

KDF_DEFAULTS = {"iterations": 3, "lanes": 4, "memory_cost": 64 * 1024}  # 64 MiB
# Master-password hardening profiles. "high" makes each guess ~5x more expensive (unlock takes ~1 s).
KDF_PROFILES = {
    "standard": dict(KDF_DEFAULTS),
    "high": {"iterations": 4, "lanes": 4, "memory_cost": 256 * 1024},   # 256 MiB
}
# Accepted range for parameters read from a vault file (protects against downgrade/DoS via edited files).
_KDF_LIMITS = {"iterations": (1, 20), "lanes": (1, 16), "memory_cost": (16 * 1024, 1024 * 1024)}
KEY_LEN = 32
NONCE_LEN = 12

__all__ = ["InvalidTag", "KDF_DEFAULTS", "KDF_PROFILES", "derive_key", "encrypt", "decrypt", "new_key", "wipe",
           "dpapi_protect", "dpapi_unprotect", "hmac_sha256"]


def __getattr__(name: str):
    if name == "InvalidTag":                      # crypto.InvalidTag stays available, loaded on demand
        from cryptography.exceptions import InvalidTag
        return InvalidTag
    raise AttributeError(name)


def new_key() -> bytes:
    return os.urandom(KEY_LEN)


def derive_key(password: str, salt: bytes, params: dict | None = None) -> bytes:
    p = params or KDF_DEFAULTS
    for k, (lo, hi) in _KDF_LIMITS.items():
        if not lo <= int(p[k]) <= hi:
            raise ValueError(f"Key-derivation parameter {k}={p[k]} is outside the accepted range.")
    from cryptography.hazmat.primitives.kdf.argon2 import Argon2id
    return Argon2id(salt=salt, length=KEY_LEN, iterations=int(p["iterations"]), lanes=int(p["lanes"]),
                    memory_cost=int(p["memory_cost"])).derive(password.encode("utf-8"))


def encrypt(key: bytes, plaintext: bytes, aad: bytes | None = None) -> tuple[bytes, bytes]:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(NONCE_LEN)
    return AESGCM(bytes(key)).encrypt(nonce, plaintext, aad), nonce


def decrypt(key: bytes, ciphertext: bytes, nonce: bytes, aad: bytes | None = None) -> bytes:
    """Raises InvalidTag on wrong key or any modification."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return AESGCM(bytes(key)).decrypt(nonce, ciphertext, aad)


def hmac_sha256(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


def wipe(buf: bytearray | None) -> None:
    """Best-effort zeroization. Python may still hold copies (immutable bytes, GC); this only
    shortens the lifetime of the buffers we own."""
    if buf is None:
        return
    for i in range(len(buf)):
        buf[i] = 0


# ---------------------------------------------------------------- Windows DPAPI
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(fn_name: str, data: bytes, entropy: bytes) -> bytes:
    if sys.platform != "win32":
        raise OSError("DPAPI requires Windows")
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    bufs = [ctypes.create_string_buffer(data, len(data)), ctypes.create_string_buffer(entropy, len(entropy))]
    inb = _Blob(len(data), ctypes.cast(bufs[0], ctypes.POINTER(ctypes.c_char)))
    ent = _Blob(len(entropy), ctypes.cast(bufs[1], ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    if not getattr(crypt32, fn_name)(ctypes.byref(inb), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def dpapi_protect(data: bytes, entropy: bytes = b"sshvault") -> bytes:
    return _dpapi("CryptProtectData", data, entropy)


def dpapi_unprotect(data: bytes, entropy: bytes = b"sshvault") -> bytes:
    return _dpapi("CryptUnprotectData", data, entropy)
