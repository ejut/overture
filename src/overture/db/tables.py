"""Index and state tables. The tracks table is a rebuildable cache of file tags;
changesets and their items (the undo journal) are the only data that cannot be regenerated."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Track(Base):
    __tablename__ = "tracks"
    __table_args__ = (
        Index("ix_tracks_inode", "device", "inode"),
        # Case-insensitive sort orders for the track list (see library.queries.SORTS).
        Index("ix_tracks_title_ci", text("title COLLATE NOCASE"), "id"),
        Index("ix_tracks_artist_ci", text("artist COLLATE NOCASE"), "id"),
        Index("ix_tracks_album_ci", text("album COLLATE NOCASE"), "id"),
        Index("ix_tracks_album_artist_ci", text("album_artist COLLATE NOCASE"), "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    path: Mapped[str] = mapped_column(Text, unique=True)
    mtime_ns: Mapped[int] = mapped_column()
    size: Mapped[int] = mapped_column()
    # Filesystem identity, used to recognise a moved file (see library.moves). Null when
    # the filesystem does not provide stable inodes or the row predates the columns.
    device: Mapped[int | None] = mapped_column(default=None)
    inode: Mapped[int | None] = mapped_column(default=None)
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
    # Audio duration in seconds (null when the file would not report one), and when the file
    # first entered the library: its creation time where the filesystem has one, else its
    # modification time at first sight. Kept across re-reads and moves.
    length_s: Mapped[float | None] = mapped_column(default=None)
    added_ns: Mapped[int | None] = mapped_column(default=None)


def _now() -> datetime:
    return datetime.now(UTC)


class Changeset(Base):
    """A batch of staged tag edits. Items double as the undo journal: each keeps the
    pre-image of the fields it changes."""

    __tablename__ = "changesets"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now)
    label: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="staged")  # staged|applied|partial|undone


class ChangesetItem(Base):
    __tablename__ = "changeset_items"
    __table_args__ = (
        Index("ix_items_changeset", "changeset_id", "id"),
        Index("ix_items_path", "path"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    changeset_id: Mapped[int] = mapped_column(ForeignKey("changesets.id", ondelete="CASCADE"))
    path: Mapped[str] = mapped_column(Text)
    # Only fields that actually change: patch holds the new values, before the old ones.
    # None means "no value" (the tag is removed).
    patch: Mapped[dict[str, Any]] = mapped_column(JSON)
    before: Mapped[dict[str, Any]] = mapped_column(JSON)
    # pending|unchanged|applied|conflict|failed|undone|undo_conflict
    status: Mapped[str] = mapped_column(String, default="pending")
    error: Mapped[str | None] = mapped_column(Text, default=None)


class Job(Base):
    """Background work. Persistent so progress survives page reloads and interrupted jobs
    can be resumed after a restart."""

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status", "status", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String)
    # queued|running|succeeded|failed|cancelled
    status: Mapped[str] = mapped_column(String, default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    total: Mapped[int] = mapped_column(Integer, default=0)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, default=None)
    error: Mapped[str | None] = mapped_column(Text, default=None)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    started_at: Mapped[datetime | None] = mapped_column(default=None)
    finished_at: Mapped[datetime | None] = mapped_column(default=None)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String, unique=True)  # case-folded
    password_hash: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(
        String, default="admin"
    )  # legacy: no longer used, every user has full access
    created_at: Mapped[datetime] = mapped_column(default=_now)


class Session(Base):
    """Login sessions. Only a hash of the cookie token is stored, so a leaked database
    cannot be used to impersonate anyone."""

    __tablename__ = "sessions"

    token_hash: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    last_seen: Mapped[datetime] = mapped_column(default=_now)
    expires_at: Mapped[datetime] = mapped_column()


class AuditFinding(Base):
    """Problems found by the last audit run; replaced wholesale on each run."""

    __tablename__ = "audit_findings"
    __table_args__ = (Index("ix_findings_check", "check_name", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    check_name: Mapped[str] = mapped_column(String)
    severity: Mapped[str] = mapped_column(String)
    message: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String, index=True)
    track_ids: Mapped[list[int]] = mapped_column(JSON)
    fix: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, default=None)


class AuditDismissed(Base):
    """Findings the user chose to ignore, by fingerprint, so they stay dismissed across runs."""

    __tablename__ = "audit_dismissed"

    fingerprint: Mapped[str] = mapped_column(String, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)


class ProviderCache(Base):
    """Cached responses from metadata providers (MusicBrainz asks clients to be frugal)."""

    __tablename__ = "provider_cache"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    body: Mapped[dict[str, Any]] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(default=_now)


class EnrichSuggestion(Base):
    """A MusicBrainz release that confidently matches a whole local album (found by a bulk
    lookup job), waiting for a person to accept or reject it."""

    __tablename__ = "enrich_suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    album_key: Mapped[str] = mapped_column(String, unique=True)
    album: Mapped[str] = mapped_column(Text)  # the local album's title, for display
    release_id: Mapped[str] = mapped_column(String)
    release_title: Mapped[str] = mapped_column(Text)
    release_artists: Mapped[list[str]] = mapped_column(JSON)
    release_date: Mapped[str | None] = mapped_column(String, default=None)
    track_count: Mapped[int] = mapped_column()
    fit: Mapped[float] = mapped_column()
    status: Mapped[str] = mapped_column(String, default="open")  # open|rejected|accepted
    created_at: Mapped[datetime] = mapped_column(default=_now)


class EnrichMiss(Base):
    """Why the bulk lookup found no confident MusicBrainz match for an album (kept so the Matches
    page can say more than "unmatched"). Replaced on every lookup of that album."""

    __tablename__ = "enrich_misses"

    id: Mapped[int] = mapped_column(primary_key=True)
    album_key: Mapped[str] = mapped_column(String, unique=True)
    reason: Mapped[str] = mapped_column(String)  # not_found | unclear
    detail: Mapped[str] = mapped_column(Text)
    candidates: Mapped[int] = mapped_column(default=0)  # releases MusicBrainz offered
    best_release_id: Mapped[str | None] = mapped_column(String, default=None)
    best_title: Mapped[str | None] = mapped_column(Text, default=None)
    best_artists: Mapped[list[str]] = mapped_column(JSON, default=list)
    best_fit: Mapped[float | None] = mapped_column(default=None)
    matched: Mapped[int | None] = mapped_column(
        default=None
    )  # of the local tracks, for the best one
    total: Mapped[int | None] = mapped_column(default=None)
    release_tracks: Mapped[int | None] = mapped_column(default=None)
    checked_at: Mapped[datetime] = mapped_column(default=_now)


class AppSetting(Base):
    """A setting changed on the settings page. Wins over the environment; deleting the row
    returns the setting to its environment or default value."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


class TrashedFile(Base):
    """A file moved out of the library (a removed duplicate). Rows stay after a restore or an
    emptied trash as a record; `batch` groups the files removed by one action."""

    __tablename__ = "trashed_files"
    __table_args__ = (Index("ix_trashed_batch", "batch"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    batch: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    label: Mapped[str] = mapped_column(Text, default="")
    path: Mapped[str] = mapped_column(Text)  # where it was in the library
    trash_path: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String, default="trashed")  # trashed|restored|purged
