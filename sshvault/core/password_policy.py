"""Master-password strength checks (offline, no dependencies, nothing leaves the PC).

The estimate is deliberately conservative: it rewards length most, penalises common passwords, keyboard and
alphabet runs, repeats and words taken from the context (user name, app name, server names).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

MIN_LENGTH = 12
MIN_SCORE = 3        # 0 very weak .. 4 very strong
LABELS = ["Very weak", "Weak", "Fair", "Strong", "Very strong"]

# Small built-in list of the most common passwords and base words (lower case).
COMMON = {
    "password", "passw0rd", "123456", "12345678", "123456789", "1234567890", "qwerty", "qwertyuiop", "letmein",
    "welcome", "admin", "administrator", "iloveyou", "monkey", "dragon", "football", "baseball", "sunshine",
    "princess", "master", "shadow", "superman", "trustno1", "abc123", "111111", "000000", "changeme", "secret",
    "root", "toor", "login", "access", "hello", "freedom", "whatever", "server", "ubuntu", "linux", "windows",
    "india", "india123", "pakistan", "computer", "internet", "default", "pass", "test", "guest", "p@ssw0rd",
    "p@ssword", "qwerty123", "password1", "password123", "admin123", "welcome1", "welcome123", "zaq12wsx",
    "1q2w3e4r", "1qaz2wsx", "asdfghjkl", "zxcvbnm", "starwars", "pokemon", "mustang", "michael", "jordan",
}
KEYBOARD_ROWS = ["qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890", "!@#$%^&*()"]


@dataclass
class Strength:
    score: int
    bits: float
    issues: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return LABELS[self.score]

    @property
    def acceptable(self) -> bool:
        return not self.issues and self.score >= MIN_SCORE


def _runs(pw: str) -> int:
    """Number of characters that belong to an ascending/descending or keyboard run of length >= 3."""
    low = pw.lower()
    hits = set()
    for i in range(len(low) - 2):
        a, b, c = low[i:i + 3]
        if ord(b) - ord(a) == ord(c) - ord(b) and abs(ord(b) - ord(a)) == 1:
            hits.update((i, i + 1, i + 2))
        for row in KEYBOARD_ROWS:
            if low[i:i + 3] in row or low[i:i + 3][::-1] in row:
                hits.update((i, i + 1, i + 2))
    return len(hits)


def assess(pw: str, context: list[str] = (), old: str | None = None) -> Strength:
    issues: list[str] = []
    if len(pw) < MIN_LENGTH:
        issues.append(f"Use at least {MIN_LENGTH} characters (a few unrelated words work well).")
    if old is not None and pw == old:
        issues.append("Choose a password different from the current one.")
    if pw != pw.strip():
        issues.append("Remove spaces at the beginning or end.")
    low = pw.lower()
    stripped = re.sub(r"[^a-z]", "", low)
    if low in COMMON or stripped in COMMON or re.sub(r"\d+$", "", low) in COMMON:
        issues.append("This is a very common password.")
    for word in context:
        w = (word or "").lower().strip()
        if len(w) >= 4 and w in low:
            issues.append(f"Don't include '{word}'.")
            break
    if old and len(old) >= 6 and (old.lower() in low or low in old.lower()):
        issues.append("Don't reuse your current password with small changes.")

    # entropy estimate: pool size per character class, reduced for runs and repeats
    pool = 0
    pool += 26 if re.search(r"[a-z]", pw) else 0
    pool += 26 if re.search(r"[A-Z]", pw) else 0
    pool += 10 if re.search(r"\d", pw) else 0
    pool += 33 if re.search(r"[^A-Za-z0-9]", pw) else 0
    pool += 100 if re.search(r"[^\x00-\x7f]", pw) else 0
    unique = len(set(pw))
    effective = max(0, len(pw) - _runs(pw) // 2 - (len(pw) - unique) // 2)
    bits = effective * math.log2(pool) if pool else 0.0
    if low in COMMON or stripped in COMMON:
        bits = min(bits, 10.0)
    if re.fullmatch(r"(.)\1*", pw or "x"):
        bits = min(bits, 4.0)
    score = 0 if bits < 28 else 1 if bits < 45 else 2 if bits < 60 else 3 if bits < 80 else 4
    if issues:
        score = min(score, 2)
    return Strength(score=score, bits=round(bits, 1), issues=issues)
