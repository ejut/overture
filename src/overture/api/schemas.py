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


class AlbumPageOut(BaseModel):
    items: list[AlbumOut]
    next_cursor: str | None
