"""Password hashing with scrypt from the standard library (no extra dependency).

Stored as `scrypt$n$r$p$salt$hash` (salt and hash base64), so parameters can be raised later
and old hashes keep verifying.
"""

import base64
import hashlib
import hmac
import secrets

# Memory use is 128 * N * r bytes (32 MiB here). Tests lower N for speed.
SCRYPT_N = 2**15
_R = 8
_P = 1
_KEYLEN = 32

MIN_LENGTH = 8
MAX_LENGTH = 256  # bound the work an attacker can make us do


class WeakPasswordError(ValueError):
    pass


def check_strength(password: str, username: str = "") -> None:
    if len(password) < MIN_LENGTH:
        raise WeakPasswordError(f"password must be at least {MIN_LENGTH} characters")
    if len(password) > MAX_LENGTH:
        raise WeakPasswordError(f"password must be at most {MAX_LENGTH} characters")
    if username and password.casefold() == username.casefold():
        raise WeakPasswordError("password must not be the same as the username")


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        password.encode(), salt=salt, n=n, r=r, p=p, dklen=_KEYLEN, maxmem=256 * n * r
    )


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _derive(password, salt, SCRYPT_N, _R, _P)
    return f"scrypt${SCRYPT_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = _derive(password, base64.b64decode(salt), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


# Verified against when the user does not exist, so login timing does not reveal usernames.
_DUMMY: str | None = None


def burn_time(password: str) -> None:
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = hash_password("overture-dummy")
    verify_password(password, _DUMMY)
