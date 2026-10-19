from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from overture.domain.models import TrackTags


class TrackOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    path: str
    folder: str
    title: str
    artist: str
    album: str
    album_artist: str
    track_number: int | None
    disc_number: int | None
    artist_key: str
    album_key: str
    length_s: float | None = None
    added_ns: int | None = None
    tags: TrackTags


class TrackPageOut(BaseModel):
    items: list[TrackOut]
    next_cursor: str | None


class AlbumOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    album_key: str
    album: str
    album_artist: str
    track_count: int
    folder: str
    cover: str | None = None


class AlbumPageOut(BaseModel):
    items: list[AlbumOut]
    next_cursor: str | None


class ArtistOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    artist_key: str
    artist: str
    album_count: int
    track_count: int


class ArtistPageOut(BaseModel):
    items: list[ArtistOut]
    next_cursor: str | None


class PatchIn(BaseModel):
    path: str
    set: dict[str, Any] = {}
    clear: list[str] = []


class StageIn(BaseModel):
    label: str = ""
    patches: list[PatchIn]


class ChangesetOut(BaseModel):
    id: int
    label: str
    status: str
    created_at: datetime
    updated_at: datetime
    counts: dict[str, int] = {}


class ChangesetItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    path: str
    status: str
    error: str | None
    patch: dict[str, Any]
    before: dict[str, Any]


class ItemPageOut(BaseModel):
    items: list[ChangesetItemOut]
    next_after: int | None


class JobOut(BaseModel):
    id: int
    kind: str
    status: str
    progress: int
    total: int
    params: dict[str, Any]
    result: dict[str, Any] | None
    error: str | None
    cancel_requested: bool
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
