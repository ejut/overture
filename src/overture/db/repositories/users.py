"""Repository for users and sessions (Core-level)."""

from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Row, delete, func, insert, select, update

from overture.db.tables import Session, User


def create_user(conn: Connection, username: str, password_hash: str, role: str) -> int:
    return int(
        conn.execute(
            insert(User).values(username=username, password_hash=password_hash, role=role)
        ).inserted_primary_key[0]  # type: ignore[index]
    )


def count_users(conn: Connection) -> int:
    return int(conn.execute(select(func.count()).select_from(User)).scalar_one())


def count_admins(conn: Connection) -> int:
    stmt = select(func.count()).select_from(User).where(User.role == "admin")
    return int(conn.execute(stmt).scalar_one())


def get_by_name(conn: Connection, username: str) -> Row[Any] | None:
    return conn.execute(select(User).where(User.username == username)).first()


def get(conn: Connection, user_id: int) -> Row[Any] | None:
    return conn.execute(select(User).where(User.id == user_id)).first()


def list_users(conn: Connection) -> list[Row[Any]]:
    return list(conn.execute(select(User).order_by(User.username)))


def update_user(conn: Connection, user_id: int, **values: Any) -> None:
    conn.execute(update(User).where(User.id == user_id).values(**values))


def delete_user(conn: Connection, user_id: int) -> None:
    conn.execute(delete(User).where(User.id == user_id))


def create_session(
    conn: Connection, token_hash: str, user_id: int, now: datetime, expires_at: datetime
) -> None:
    conn.execute(
        insert(Session).values(
            token_hash=token_hash,
            user_id=user_id,
            created_at=now,
            last_seen=now,
            expires_at=expires_at,
        )
    )


def session_with_user(conn: Connection, token_hash: str) -> Row[Any] | None:
    stmt = (
        select(Session.expires_at, Session.last_seen, User.id, User.username, User.role)
        .join(User, User.id == Session.user_id)
        .where(Session.token_hash == token_hash)
    )
    return conn.execute(stmt).first()  # type: ignore[return-value]


def touch_session(conn: Connection, token_hash: str, now: datetime, expires_at: datetime) -> None:
    conn.execute(
        update(Session)
        .where(Session.token_hash == token_hash)
        .values(last_seen=now, expires_at=expires_at)
    )


def delete_session(conn: Connection, token_hash: str) -> None:
    conn.execute(delete(Session).where(Session.token_hash == token_hash))


def delete_user_sessions(conn: Connection, user_id: int, *, keep: str | None = None) -> None:
    stmt = delete(Session).where(Session.user_id == user_id)
    if keep:
        stmt = stmt.where(Session.token_hash != keep)
    conn.execute(stmt)


def delete_expired(conn: Connection, now: datetime) -> None:
    conn.execute(delete(Session).where(Session.expires_at < now))
