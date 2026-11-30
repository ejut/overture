"""Match a local album to a MusicBrainz release and stage the differences as a changeset."""

import os
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from overture.changes import engine as changes
from overture.config import Settings
from overture.db.tables import Track
from overture.domain.models import TagPatch, TrackTags
from overture.domain.normalize import effective_album_artist
from overture.providers.base import Candidate, ProviderError, Release, ReleaseSource, ReleaseTrack
from overture.providers.matcher import LocalTrack, assess, match_tracks
from overture.providers.musicbrainz import MusicBrainzClient

# What a user can choose to take from the release.
FIELD_GROUPS = ("ids", "title", "artists", "album", "album_artists", "date", "numbers", "genres")
# Ticked by default on the Match page: what identifies and describes the album. Track-level
# fields (titles, track artists, numbers) are opt-in because they overwrite what is there.
DEFAULT_FIELDS = ("ids", "album", "album_artists", "date")
# Bulk accept runs unattended on many albums, so it only adds the release and recording ids.
BULK_FIELDS = ("ids",)
DETAIL_LIMIT = 5  # releases fetched in full to judge the fit (one request each)
YEAR_BONUS = 0.1  # added to the fit of a release dated in the wanted year
RESULT_LIMIT = 15


class EnrichError(changes.ChangesetError):
    pass


_SOURCE_NAMES = {"musicbrainz": "MusicBrainz", "discogs": "Discogs"}


@dataclass
class ScoredCandidate:
    candidate: Candidate
    matched: int
    total: int
    checked: bool
    fit: float


def require_identity(settings: Settings) -> None:
    ua = settings.musicbrainz_user_agent
    if "@" not in ua and "http" not in ua or "you@example.com" in ua:
        raise EnrichError(
            "MusicBrainz requires contact details: set OVERTURE_MUSICBRAINZ_USER_AGENT to "
            'something like "Overture/0.1 (you@yourdomain.example)"'
        )


def _album_tracks(engine: Engine, album_key: str) -> list[Any]:
    with engine.connect() as conn:
        rows = conn.execute(
            select(Track.id, Track.path, Track.folder, Track.tags).where(
                Track.album_key == album_key
            )
        ).all()
    if not rows:
        raise EnrichError(f"no tracks for album {album_key!r}")
    return list(rows)


def _local(rows: Sequence[Any]) -> list[LocalTrack]:
    return [
        LocalTrack(
            r.id, r.tags.get("title") or "", r.tags.get("track_number"), r.tags.get("disc_number")
        )
        for r in rows
    ]


_BRACKETED = re.compile(r"\s*[\[(][^\])]*[\])]\s*")
_NOISE = re.compile(
    r"\b(19|20)\d{2}\b|\b(flac|mp3|aac|ogg|opus|wav|lossless|320|v0|v2|cbr|vbr|web|cd|vinyl|"
    r"remaster(ed)?|deluxe|expanded|anniversary|reissue|bonus)\b",
    re.IGNORECASE,
)


_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")
# "Album [Disc 1]", "Album (CD 2)", "Album - Disc 2", "Album CD1": the disc is not part of the
# release title MusicBrainz knows, and a quoted search with it finds nothing.
_DISC_MARK = re.compile(
    r"\s*(?:[\[(]\s*(?:disc|disk|cd)\s*\d+[^\])]*[\])]|[-–:,]?\s*\b(?:disc|disk|cd)\s*\d+)\s*$",
    re.IGNORECASE,
)


def without_disc(album: str) -> str:
    """The album title without a trailing disc marker ("[Disc 1]", "CD2", "- Disc 2")."""
    stripped = _DISC_MARK.sub("", album).strip()
    return stripped or album


def parse_folder_name(name: str) -> tuple[str | None, str, str | None]:
    """Best-guess (artist, album, year) from a name like "The Who - Sell Out (1967) [FLAC]".

    Bracketed groups that look like a year, a format or an edition note are dropped (the year in
    them is kept as the year hint); then "Artist - Album" and "1967 - Album" are split. The artist
    is None when the name has none.
    """
    year: str | None = None

    def drop(match: re.Match[str]) -> str:
        nonlocal year
        if _NOISE.search(match.group(0)):
            found = _YEAR.search(match.group(0))
            year = year or (found.group(1) if found else None)
            return " "
        return match.group(0)

    text = _BRACKETED.sub(drop, name)
    text = " ".join(text.replace("_", " ").split())
    if " - " in text:
        first, rest = text.split(" - ", 1)
        if re.fullmatch(r"(19|20)\d{2}", first.strip()):
            return None, rest.strip(), year or first.strip()
        return first.strip(), rest.strip(), year
    return None, text, year


def clean_folder_name(name: str) -> tuple[str | None, str]:
    artist, album, _ = parse_folder_name(name)
    return artist, album


def guess_search(rows: Sequence[Any], roots: Sequence[Path] = ()) -> tuple[str, str, str]:
    """(artist, album, year) to search for: the tracks' tags by majority vote, then the folder
    names. The year is "" when nothing says."""
    albums = Counter(r.tags.get("album") for r in rows if r.tags.get("album"))
    artists = Counter(effective_album_artist(TrackTags(**r.tags)) for r in rows)
    artists.pop("", None)
    folder = Path(rows[0].folder)
    folder_artist, folder_album, folder_year = parse_folder_name(folder.name)
    years = Counter(
        (r.tags.get("date") or "")[:4] for r in rows if (r.tags.get("date") or "")[:4].isdigit()
    )
    year = years.most_common(1)[0][0] if years else (folder_year or "")
    album = without_disc(albums.most_common(1)[0][0] if albums else folder_album)
    if artists:
        artist = artists.most_common(1)[0][0]
    elif folder_artist:
        artist = folder_artist
    else:
        parent = folder.parent
        in_roots = {r.resolve() for r in roots}
        artist = "" if parent.resolve() in in_roots else parent.name
    return artist, album, year


def guess_for_album(
    engine: Engine, album_key: str, roots: Sequence[Path] = ()
) -> tuple[str, str, str]:
    return guess_search(_album_tracks(engine, album_key), roots)


def find_candidates(
    engine: Engine,
    client: ReleaseSource,
    album_key: str,
    *,
    detail: int = DETAIL_LIMIT,
    artist: str | None = None,
    album: str | None = None,
    year: str | None = None,
    roots: Sequence[Path] = (),
) -> list[ScoredCandidate]:
    """Releases that might be this album. `artist` / `album` / `year` override the guessed
    search terms (an empty string means "do not constrain on that").

    Many releases of one album share a title and score identically, and local tracks often
    differ a little from the original (a split or merged track), so when a year is known the
    search is repeated restricted to that year and releases from that year rank first."""
    rows = _album_tracks(engine, album_key)
    local = _local(rows)
    guessed_artist, guessed_album, guessed_year = guess_search(rows, roots)
    artist = guessed_artist if artist is None else artist.strip()
    album = guessed_album if album is None else album.strip()
    year = guessed_year if year is None else year.strip()

    candidates = client.search_releases(artist, album)
    if year:
        known = {c.id for c in candidates}
        try:
            candidates += [
                c
                for c in client.search_releases(artist, album, limit=10, year=year)
                if c.id not in known
            ]
        except ProviderError:
            pass  # the year only sharpens the ranking: the plain search is enough to go on

    def year_bonus(c: Candidate) -> float:
        return YEAR_BONUS if year and (c.date or "").startswith(year) else 0.0

    # Cheap ranking first, then spend requests on the most promising few.
    ranked = sorted(candidates, key=lambda c: -(assess(local, c, None).score + year_bonus(c)))
    out: list[ScoredCandidate] = []
    for i, cand in enumerate(ranked):
        if i < detail:
            try:
                cand.release = client.get_release(cand.id)
            except ProviderError:
                cand.release = None  # still listed, as an unchecked estimate (MusicBrainz busy)
            else:
                cand.track_count = cand.track_count or len(
                    cand.release.tracks
                )  # Discogs: unknown until fetched
        a = assess(local, cand, cand.release)
        out.append(
            ScoredCandidate(
                cand, a.matched, a.total, cand.release is not None, a.score + year_bonus(cand)
            )
        )
    # Releases whose tracks were actually compared come first (an estimate is optimistic), best
    # fit within each group; among equals the earliest release.
    return sorted(out, key=lambda s: (not s.checked, -s.fit, s.candidate.date or "9999"))[
        :RESULT_LIMIT
    ]


def _patch_for(
    row: Any, release: Release, remote: ReleaseTrack, fields: Sequence[str]
) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if "ids" in fields and release.source == "musicbrainz":
        values["musicbrainz_albumid"] = release.id
        if remote.recording_id:
            values["musicbrainz_recordingid"] = remote.recording_id
    if "genres" in fields and release.genres:
        values["genres"] = release.genres
    if "title" in fields:
        values["title"] = remote.title
    if "artists" in fields and remote.artists:
        values["artists"] = remote.artists
    if "album" in fields:
        values["album"] = release.title
    if "album_artists" in fields and release.artists:
        values["album_artists"] = release.artists
    if "date" in fields and release.date:
        values["date"] = release.date
    if "numbers" in fields:
        values["track_number"] = remote.number
        values["track_total"] = release.disc_totals.get(remote.disc) or len(release.tracks)
        if release.disc_count > 1:
            values["disc_number"] = remote.disc
            values["disc_total"] = release.disc_count
    return values


@dataclass
class StagedMatch:
    changeset_id: int
    matched: int
    unmatched: int


def _album_patches(
    engine: Engine,
    client: ReleaseSource,
    album_key: str,
    release_id: str,
    fields: Sequence[str],
    cover: str | None = None,
) -> tuple[list[TagPatch], Release, int, int]:
    """Patches that bring one local album in line with a release, the release, how many tracks
    were matched to a release track, and how many were not.

    Unmatched tracks (a song split in two, a bonus track) cannot get track-level data (title, no.,
    recording id) but still belong to the album, so they get the album-level fields that were
    chosen: release id, album title, album artist, date, and the artist the matched tracks share.
    If nothing matched at all, nothing is tagged: the release is probably the wrong one."""
    rows = _album_tracks(engine, album_key)
    try:
        release = client.get_release(release_id)
    except ProviderError as exc:
        raise EnrichError(str(exc)) from exc
    mapping = match_tracks(_local(rows), release)
    if not mapping:
        return [], release, 0, len(rows)
    shared_artists = Counter(tuple(r.artists) for r in mapping.values() if r.artists)
    common = list(shared_artists.most_common(1)[0][0]) if shared_artists else []
    patches = []
    for row in rows:
        remote = mapping.get(row.id)
        values = (
            _patch_for(row, release, remote, fields)
            if remote is not None
            else _album_level(release, fields, common)
        )
        if cover:
            values = {**values, "cover": cover}  # the release's cover goes on every track
        if values:
            patches.append(TagPatch(path=Path(os.fspath(row.path)), set=values))
    return patches, release, len(mapping), len(rows) - len(mapping)


def _album_level(release: Release, fields: Sequence[str], artists: list[str]) -> dict[str, Any]:
    """The part of a release that applies to every track of the album, matched or not."""
    values: dict[str, Any] = {}
    if "ids" in fields and release.source == "musicbrainz":
        values["musicbrainz_albumid"] = release.id
    if "genres" in fields and release.genres:
        values["genres"] = release.genres
    if "album" in fields:
        values["album"] = release.title
    if "album_artists" in fields and release.artists:
        values["album_artists"] = release.artists
    if "date" in fields and release.date:
        values["date"] = release.date
    if "artists" in fields and artists:
        values["artists"] = artists
    return values


def _check_fields(fields: Sequence[str], cover: str | None = None) -> None:
    unknown = set(fields) - set(FIELD_GROUPS)
    if unknown:
        raise EnrichError(f"unknown field group(s): {', '.join(sorted(unknown))}")
    if not fields and not cover:
        raise EnrichError("choose at least one thing to take from the release")


def stage_match(
    engine: Engine,
    client: ReleaseSource,
    roots: Sequence[Path],
    album_key: str,
    release_id: str,
    fields: Sequence[str],
    cover: str | None = None,
) -> StagedMatch:
    _check_fields(fields, cover)
    patches, release, matched, unmatched = _album_patches(
        engine, client, album_key, release_id, fields, cover
    )
    if not matched:
        raise EnrichError("none of the tracks could be matched to that release")
    cs_id = changes.stage(
        engine,
        patches,
        roots,
        label=f"{_SOURCE_NAMES.get(release.source, release.source)}: {release.title}",
    )
    return StagedMatch(cs_id, matched, unmatched)


@dataclass
class PreviewTrack:
    id: int
    path: str
    title: str  # the local title
    remote: ReleaseTrack | None  # the release track it was matched to, if any
    changes: list[tuple[str, Any, Any]]  # (tag, current value, new value) for tags that differ


@dataclass
class MatchPreview:
    release: Release
    tracks: list[PreviewTrack]
    unmatched_remote: list[ReleaseTrack]  # release tracks no local track was matched to


def preview_match(
    engine: Engine,
    client: ReleaseSource,
    album_key: str,
    release_id: str,
    fields: Sequence[str],
    cover: str | None = None,
) -> MatchPreview:
    """What `stage_match` would change, track by track, without staging anything."""
    _check_fields(fields, cover)
    patches, release, _, _ = _album_patches(engine, client, album_key, release_id, fields, cover)
    rows = _album_tracks(engine, album_key)
    mapping = match_tracks(_local(rows), release)
    new = {os.fspath(p.path): p.set for p in patches}
    tracks = []
    for row in sorted(
        rows,
        key=lambda r: (r.tags.get("disc_number") or 0, r.tags.get("track_number") or 0, r.path),
    ):
        diffs = [
            (tag, row.tags.get(tag), value)
            for tag, value in new.get(os.fspath(row.path), {}).items()
            if row.tags.get(tag) != value
            and not (row.tags.get(tag) in (None, [], "") and value in (None, [], ""))
        ]
        tracks.append(
            PreviewTrack(row.id, row.path, row.tags.get("title") or "", mapping.get(row.id), diffs)
        )
    used = {id(r) for r in mapping.values()}
    leftover = [t for t in release.tracks if id(t) not in used]
    return MatchPreview(release, tracks, leftover)


def stage_matches(
    engine: Engine,
    client: MusicBrainzClient,
    roots: Sequence[Path],
    matches: Sequence[tuple[str, str]],
    fields: Sequence[str],
    covers: Mapping[str, str] | None = None,
) -> StagedMatch:
    """Several albums at once, as one changeset. `matches` is [(album_key, release_id)];
    `covers` maps an album key to a stored cover (artwork sha) to put on all its tracks."""
    _check_fields(fields, "covers" if covers else None)
    patches: list[TagPatch] = []
    matched = unmatched = 0
    for album_key, release_id in matches:
        album_patches, _, found, missed = _album_patches(
            engine, client, album_key, release_id, fields, (covers or {}).get(album_key)
        )
        patches += album_patches
        matched += found
        unmatched += missed
    if not matched:
        raise EnrichError("none of the tracks could be matched")
    cs_id = changes.stage(
        engine, patches, roots, label=f"MusicBrainz: {len(matches)} albums (accepted suggestions)"
    )
    return StagedMatch(cs_id, matched, unmatched)
