"""Provider-neutral types for release lookups."""

from dataclasses import dataclass, field


class ProviderError(Exception):
    """A lookup failed (network, rate limit, bad response)."""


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
    id: str
    title: str
    artists: list[str]
    date: str | None
    country: str | None
    tracks: list[ReleaseTrack] = field(default_factory=list)
    disc_totals: dict[int, int] = field(default_factory=dict)  # disc -> track count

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
