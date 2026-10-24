"""Provider-neutral types for release lookups."""

from dataclasses import dataclass, field
from typing import Protocol


class ProviderError(Exception):
    """A lookup failed (network, rate limit, bad response)."""


class ReleaseSource(Protocol):
    """What the matching code needs from a source of releases (MusicBrainz, Discogs)."""

    def search_releases(
        self, artist: str, album: str, *, limit: int = 25, year: str | None = None
    ) -> list["Candidate"]: ...

    def get_release(self, release_id: str, /) -> "Release": ...


@dataclass(frozen=True)
class ReleaseTrack:
    disc: int
    number: int
    title: str
    artists: list[str]
    recording_id: str | None = None
    length_ms: int | None = None


@dataclass
class Release:
    """A release from some source. `id` is that source's own id (a MusicBrainz UUID, a Discogs
    number); `source` names the source, so MusicBrainz ids are only written for MusicBrainz."""

    id: str
    title: str
    artists: list[str]
    date: str | None
    country: str | None
    tracks: list[ReleaseTrack] = field(default_factory=list)
    disc_totals: dict[int, int] = field(default_factory=dict)  # disc -> track count
    genres: list[str] = field(default_factory=list)  # genres and styles, where the source has them
    source: str = "musicbrainz"
    group_id: str | None = None  # MusicBrainz release group, which Fanart.tv files covers under
    label: str | None = None  # record label and catalogue number, shown but not written to tags
    catalog_number: str | None = None

    @property
    def disc_count(self) -> int:
        return len(self.disc_totals) or 1


@dataclass
class Candidate:
    """A search hit; `release` is filled in once the full release has been fetched."""

    id: str
    title: str
    artists: list[str]
    date: str | None
    country: str | None
    track_count: int
    score: int  # the provider's own 0-100 text-match score
    release: Release | None = None


@dataclass
class ArtistInfo:
    """What MusicBrainz knows about an artist (no biography or images; see `links`)."""

    id: str
    name: str
    type: str | None = None  # "Person", "Group", ...
    country: str | None = None
    area: str | None = None
    begin: str | None = None
    end: str | None = None
    ended: bool = False
    disambiguation: str = ""
    genres: list[str] = field(default_factory=list)
    links: dict[str, str] = field(default_factory=dict)  # kind -> url
