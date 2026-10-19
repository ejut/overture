"""Local accounts and cookie sessions.

Users live in the database with scrypt-hashed passwords. A login creates a random session
token; the browser gets it in an HttpOnly cookie and the database keeps only its SHA-256.
Two roles: `admin` (everything) and `viewer` (read-only).
"""

import hashlib
import re
import secrets
import threading
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError

from overture.config import Settings
from overture.db.repositories import users as repo
from overture.security import passwords

COOKIE = "overture_session"
ROLES = ("admin", "viewer")
_TOUCH_AFTER = timedelta(hours=1)  # slide the expiry at most this often
_USERNAME = re.compile(r"^[^\s\x00-\x1f]{1,64}$")
_create_lock = threading.RLock()


class AuthError(Exception):
    pass


class UsernameTakenError(AuthError):
    pass


class NotFoundError(AuthError):
    pass


class LastAdminError(AuthError):
    """The operation would leave Overture without an administrator."""


class SetupClosedError(AuthError):
    pass


@dataclass(frozen=True)
class AuthUser:
    id: int
    username: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


# Used when authentication is disabled: whoever can reach the service is trusted.
LOCAL_ADMIN = AuthUser(0, "local", "admin")


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)  # the database stores naive UTC


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_username(username: str) -> str:
    # NFKC so "é" typed as one character or as e + accent is the same account
    name = unicodedata.normalize("NFKC", username).strip().casefold()
    if not _USERNAME.match(name):
        raise AuthError("username must be 1-64 characters without spaces")
    return name


def normalize_throttle_key(username: str) -> str:
    """The username as the login throttle sees it (never raises, unlike normalize_username)."""
    return unicodedata.normalize("NFKC", username).strip().casefold()


def _user(row: Any) -> AuthUser:
    return AuthUser(row.id, row.username, row.role)


def create_user(engine: Engine, username: str, password: str, role: str = "viewer") -> AuthUser:
    if role not in ROLES:
        raise AuthError(f"role must be one of: {', '.join(ROLES)}")
    name = normalize_username(username)
    passwords.check_strength(password, name)
    digest = passwords.hash_password(password)
    try:
        with _create_lock, engine.begin() as conn:
            user_id = repo.create_user(conn, name, digest, role)
    except IntegrityError:
        raise UsernameTakenError(f"user {name!r} already exists") from None
    return AuthUser(user_id, name, role)


def has_users(engine: Engine) -> bool:
    with engine.connect() as conn:
        return repo.count_users(conn) > 0


def create_first_admin(engine: Engine, username: str, password: str) -> AuthUser:
    """Create the initial administrator; refuses once any user exists."""
    with _create_lock:
        if has_users(engine):
            raise SetupClosedError("setup is already complete")
        return create_user(engine, username, password, "admin")


def bootstrap_admin(engine: Engine, settings: Settings) -> bool:
    """Create the admin named by OVERTURE_ADMIN_USER/PASSWORD if there are no users yet."""
    if not (settings.admin_user and settings.admin_password) or has_users(engine):
        return False
    create_first_admin(engine, settings.admin_user, settings.admin_password)
    return True


def authenticate(engine: Engine, username: str, password: str) -> AuthUser | None:
    try:
        name = normalize_username(username)
    except AuthError:
        passwords.burn_time(password)
        return None
    with engine.connect() as conn:
        row = repo.get_by_name(conn, name)
    if row is None:
        passwords.burn_time(password)  # same cost as a real check
        return None
    if not passwords.verify_password(password, row.password_hash):
        return None
    return _user(row)


def start_session(engine: Engine, user_id: int, days: int) -> str:
    token = secrets.token_urlsafe(32)
    now = _utcnow()
    with engine.begin() as conn:
        repo.delete_expired(conn, now)
        repo.create_session(conn, hash_token(token), user_id, now, now + timedelta(days=days))
    return token


def user_for_token(engine: Engine, token: str, days: int) -> AuthUser | None:
    digest = hash_token(token)
    now = _utcnow()
    with engine.connect() as conn:
        row = repo.session_with_user(conn, digest)
    if row is None or row.expires_at < now:
        return None
    if now - row.last_seen > _TOUCH_AFTER:
        with engine.begin() as conn:
            repo.touch_session(conn, digest, now, now + timedelta(days=days))
    return AuthUser(row.id, row.username, row.role)


def end_session(engine: Engine, token: str) -> None:
    with engine.begin() as conn:
        repo.delete_session(conn, hash_token(token))


def list_users(engine: Engine) -> list[Any]:
    with engine.connect() as conn:
        return repo.list_users(conn)


def _require_user(conn: Any, user_id: int) -> Any:
    row = repo.get(conn, user_id)
    if row is None:
        raise NotFoundError(f"user {user_id} does not exist")
    return row


def set_password(
    engine: Engine, user_id: int, new_password: str, *, keep_token: str | None = None
) -> None:
    """Change a password and sign the user out everywhere (except `keep_token`)."""
    with engine.begin() as conn:
        row = _require_user(conn, user_id)
        passwords.check_strength(new_password, row.username)
        repo.update_user(conn, user_id, password_hash=passwords.hash_password(new_password))
        repo.delete_user_sessions(
            conn, user_id, keep=hash_token(keep_token) if keep_token else None
        )


def change_own_password(
    engine: Engine, user: AuthUser, current: str, new: str, *, keep_token: str | None
) -> bool:
    if authenticate(engine, user.username, current) is None:
        return False
    set_password(engine, user.id, new, keep_token=keep_token)
    return True


def set_role(engine: Engine, user_id: int, role: str) -> None:
    if role not in ROLES:
        raise AuthError(f"role must be one of: {', '.join(ROLES)}")
    with _create_lock, engine.begin() as conn:
        row = _require_user(conn, user_id)
        if row.role == "admin" and role != "admin" and repo.count_admins(conn) <= 1:
            raise LastAdminError("cannot demote the last administrator")
        repo.update_user(conn, user_id, role=role)


def delete_user(engine: Engine, user_id: int) -> None:
    with _create_lock, engine.begin() as conn:
        row = _require_user(conn, user_id)
        if row.role == "admin" and repo.count_admins(conn) <= 1:
            raise LastAdminError("cannot delete the last administrator")
        repo.delete_user(conn, user_id)  # sessions go with it (ON DELETE CASCADE)


def make_setup_code() -> str:
    return secrets.token_urlsafe(9)
