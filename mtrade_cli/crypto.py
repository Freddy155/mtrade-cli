"""Password hashing and Phoenix encryption (from CryptoService.cs)."""

from __future__ import annotations

import hashlib
import random
import string


def md5_hash(value: str) -> str:
    if not value:
        return ""
    return hashlib.md5(value.encode("ascii")).hexdigest()


def pbkdf2_hash(value: str) -> str:
    if not value:
        return ""
    digest = hashlib.pbkdf2_hmac(
        "sha512",
        value.encode("utf-8"),
        b"MUBASHER",
        10000,
        dklen=64,
    )
    return digest.hex()


def _char_to_hex(ch: str) -> str:
    code = ord(ch)
    high = (code >> 8) & 0xFF
    low = code & 0xFF
    return f"{high:02x}{low:02x}"


def _unicode_escape(s: str) -> str:
    if not s:
        return ""
    return "".join(f"\\u{_char_to_hex(c)}" for c in s)


def phoenix_encrypt(data: str) -> str:
    """Custom obfuscation used for Phoenix price auth field 21."""
    if not data:
        return data
    raw = data.encode("latin-1", errors="replace")
    if raw and raw[0] == 25:
        return data

    escaped = _unicode_escape(data).encode("latin-1", errors="replace")
    b = 24
    while True:
        b2 = random.randint(32, 127)
        if b2 == 61:
            continue
        break

    out = bytearray(len(escaped) + 2)
    out[0] = 25
    out[1] = b2
    for i, byte in enumerate(escaped, start=2):
        num = byte + b + b2
        if num > 126:
            num -= 86
        out[i] = num
    return out.decode("latin-1", errors="replace")
