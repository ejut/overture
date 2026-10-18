"""Response cache in the database (table `provider_cache`)."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, delete, select
from sqlalchemy.dialects.sqlite import insert

from overture.db.tables import ProviderCache


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)  # naive UTC, as stored


class ResponseCache:
    def __init__(self, engine: Engine, ttl: timedelta) -> None:
        self._engine = engine
        self._ttl = ttl

    def get(self, key: str) -> dict[str, Any] | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(ProviderCache.body, ProviderCache.fetched_at).where(ProviderCache.key == key)
            ).first()
        if row is None or _now() - row.fetched_at > self._ttl:
            return None
        body: dict[str, Any] = row.body
        return body

    def put(self, key: str, body: dict[str, Any]) -> None:
        stmt = insert(ProviderCache).values(key=key, body=body, fetched_at=_now())
        stmt = stmt.on_conflict_do_update(
            index_elements=["key"],
            set_={"body": stmt.excluded.body, "fetched_at": stmt.excluded.fetched_at},
        )
        with self._engine.begin() as conn:
            conn.execute(stmt)
            conn.execute(delete(ProviderCache).where(ProviderCache.fetched_at < _now() - self._ttl))
