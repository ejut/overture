"""Stand-ins for MusicBrainz, the Cover Art Archive and the cover search, answering from the demo
catalogue. They have the methods of the real clients that the app calls, so the match dialog, the
Matches page and the cover picker work offline, the same way every time."""

from overture.demo import covers
from overture.demo.catalog import ALBUMS, Album, by_release_id
from overture.providers.base import ArtistInfo, Candidate, ProviderError, Release, ReleaseTrack
from overture.providers.covers import CoverCandidate
from overture.providers.matcher import similarity

MIN_SIMILARITY = 0.6
BONUS_TRACKS = ("Demo (Early Version)", "Live Rehearsal")
COVER_HOST = "https://demo.mzstatic.com"  # never fetched: `DemoCoverFinder.fetch` draws the image


def _discs(album: Album) -> list[int]:
    """The disc of each track: an album split over discs puts the first half on disc 1."""
    per = -(-len(album.tracks) // album.discs)
    return [i // per + 1 for i in range(len(album.tracks))]


def _known(artist: str, title: str) -> list[Album]:
    return [
        a
        for a in ALBUMS
        if a.known
        and similarity(title, a.title) >= MIN_SIMILARITY
        and (not artist or similarity(artist, a.artist) >= MIN_SIMILARITY)
    ]


class DemoMusicBrainz:
    def close(self) -> None:
        pass

    def search_releases(
        self, artist: str, album: str, *, limit: int = 25, year: str | None = None
    ) -> list[Candidate]:
        out = []
        for a in _known(artist, album):
            if year and not a.date.startswith(year):
                continue
            out.append(
                Candidate(a.release_id, a.title, [a.artist], a.date, a.country, len(a.tracks), 100)
            )
            for edition in a.extra_editions:
                out.append(
                    Candidate(
                        a.edition_id(edition),
                        f"{a.title} ({edition})",
                        [a.artist],
                        f"{int(a.year) + 10}-01-01",
                        "XW",
                        len(a.tracks) + len(BONUS_TRACKS),
                        90,
                    )
                )
        return out[:limit]

    def get_release(self, release_id: str, /) -> Release:
        found = by_release_id().get(release_id)
        if found is None:
            raise ProviderError("MusicBrainz does not know that one")
        album, edition = found
        titles = list(album.tracks) + (list(BONUS_TRACKS) if edition else [])
        lengths = list(album.lengths) + ([180, 240] if edition else [])
        discs = _discs(album) + ([album.discs] * len(BONUS_TRACKS) if edition else [])
        tracks, numbers = [], dict.fromkeys(range(1, album.discs + 1), 0)
        for i, (title, seconds, disc) in enumerate(zip(titles, lengths, discs, strict=True)):
            numbers[disc] += 1
            tracks.append(
                ReleaseTrack(
                    disc,
                    numbers[disc],
                    title,
                    [album.artist],
                    album.recording_id(i),
                    seconds * 1000,
                )
            )
        return Release(
            id=release_id,
            title=f"{album.title} ({edition})" if edition else album.title,
            artists=[album.artist],
            date=f"{int(album.year) + 10}-01-01" if edition else album.date,
            country="XW" if edition else album.country,
            tracks=tracks,
            disc_totals=numbers,
            genres=[album.genre],
            group_id=album.release_id,
        )

    def find_artist(self, name: str) -> ArtistInfo | None:
        return None  # the artist pages show "Not found on MusicBrainz" for the made-up artists

    def get_artist(self, mbid: str) -> ArtistInfo:
        raise ProviderError("MusicBrainz does not know that one")


class DemoCoverArt:
    def close(self) -> None:
        pass

    def front(self, release_id: str, *, size: int = 1200) -> bytes:
        found = by_release_id().get(release_id)
        if found is None:
            raise ProviderError("The Cover Art Archive has no front cover for that release")
        album, _ = found
        return covers.cover(album.artist, album.title, size=min(size, 600))


class DemoCoverFinder:
    def close(self) -> None:
        pass

    def sources(self, release_group_id: str | None = None) -> list[str]:
        return ["Apple Music", "Deezer"]

    def find(
        self, artist: str, album: str, *, release_group_id: str | None = None
    ) -> list[CoverCandidate]:
        out = []
        for a in _known(artist, album) or [a for a in ALBUMS if similarity(album, a.title) >= 0.6]:
            for variant, source in enumerate(("Apple Music", "Deezer")):
                out.append(
                    CoverCandidate(
                        source, f"{a.title} by {a.artist}", f"{COVER_HOST}/{a.release_id}/{variant}"
                    )
                )
        return out

    def fetch(self, url: str) -> bytes:
        try:
            release_id, variant = url.removeprefix(COVER_HOST + "/").split("/")
            album = next(a for a in ALBUMS if a.release_id == release_id)
        except (ValueError, StopIteration):
            raise ProviderError("not a demo cover") from None
        return covers.cover(album.artist, album.title, variant=int(variant))
