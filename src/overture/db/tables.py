"""Index and state tables. The tracks table is a rebuildable cache of file tags;
changesets, items and the journal are the only data that cannot be regenerated."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Track(Base):
    __tablename__ = "tracks"

    id: Mapped[int] = mapped_column(primary_key=True)
    path: Mapped[str] = mapped_column(Text, unique=True)
    mtime_ns: Mapped[int] = mapped_column()
    size: Mapped[int] = mapped_column()
    tags: Mapped[dict[str, Any]] = mapped_column(JSON)

    # Derived from tags at index time (see library.scanner.track_row); used for
    # display, FTS and grouping. album_artist falls back to the first track artist.
    title: Mapped[str] = mapped_column(Text, default="")
    artist: Mapped[str] = mapped_column(Text, default="")
    album: Mapped[str] = mapped_column(Text, default="")
    album_artist: Mapped[str] = mapped_column(Text, default="")
    track_number: Mapped[int | None] = mapped_column(default=None)
    disc_number: Mapped[int | None] = mapped_column(default=None)
    artist_key: Mapped[str] = mapped_column(String, index=True)
    album_key: Mapped[str] = mapped_column(String, index=True)
    folder: Mapped[str] = mapped_column(Text, index=True)


class Changeset(Base):
    __tablename__ = "changesets"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)
    label: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="staged")  # staged|applied|undone|failed


class ChangesetItem(Base):
    __tablename__ = "changeset_items"
    __table_args__ = (Index("ix_items_changeset", "changeset_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    changeset_id: Mapped[int] = mapped_column(ForeignKey("changesets.id", ondelete="CASCADE"))
    path: Mapped[str] = mapped_column(Text)
    patch: Mapped[dict[str, Any]] = mapped_column(JSON)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSON, default=None)  # pre-image
    status: Mapped[str] = mapped_column(String, default="pending")
    error: Mapped[str | None] = mapped_column(Text, default=None)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, default=None)
