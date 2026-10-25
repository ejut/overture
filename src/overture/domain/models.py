"""Canonical Track, Album, Artist and TagPatch types."""

from pathlib import Path

from pydantic import BaseModel, Field


class TrackTags(BaseModel):
    """Format-independent tag set. Multi-valued fields are lists."""

    title: str | None = None
    artists: list[str] = Field(default_factory=list)
    album: str | None = None
    album_artists: list[str] = Field(default_factory=list)
    genres: list[str] = Field(default_factory=list)
    composers: list[str] = Field(default_factory=list)
    comment: str | None = None
    # True or None: "not a compilation" is simply the absence of the tag.
    compilation: bool | None = None
    track_number: int | None = None
    track_total: int | None = None
    disc_number: int | None = None
    disc_total: int | None = None
    date: str | None = None  # ISO 8601 partial: YYYY, YYYY-MM or YYYY-MM-DD
    musicbrainz_recordingid: str | None = None
    musicbrainz_albumid: str | None = None
    # ID3 files only: the version of the tag in the file, "2.3" or "2.4" (None for other formats).
    # Setting it converts the tag to that version.
    id3_version: str | None = None
    # SHA-1 of the front cover image bytes (the image itself lives in the file and, once
    # touched by Overture, in the artwork blob store).
    cover: str | None = None


class TagPatch(BaseModel):
    """Changes to apply to one file. Only fields in `set` are touched."""

    path: Path
    set: dict[str, object] = Field(default_factory=dict)
    clear: list[str] = Field(default_factory=list)
