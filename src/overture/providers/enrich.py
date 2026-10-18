"""Match a local album to a MusicBrainz release and stage the differences as a changeset."""

import os
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from overture.changes import engine as changes
from overture.config import Settings
from overture.db.tables import Track
from overture.domain.models import TagPatch, TrackTags
from overture.domain.normalize import effective_album_artist
from overture.providers.base import Candidate, ProviderError, Release, ReleaseTrack
from overture.providers.matcher import LocalTrack, assess, match_tracks
from overture.providers.musicbrainz import MusicBrainzClient

# What a user can choose to take from the release.
FIELD_GROUPS = ("ids", "title", "artists", "album", "album_artists", "date", "numbers")
DEFAULT_FIELDS = ("ids",)
DETAIL_LIMIT = 4  # releases fetched in full to judge the fit (one request each)


class EnrichError(changes.ChangesetError):
    pass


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


def _guess(rows: Sequence[Any]) -> tuple[str, str]:
    """(artist, album) to search for: majority vote over the tracks, folder names as fallback."""
    albums = Counter(r.tags.get("album") for r in rows if r.tags.get("album"))
    artists = Counter(effective_album_artist(TrackTags(**r.tags)) for r in rows)
    artists.pop("", None)
    folder = Path(rows[0].folder)
    album = albums.most_common(1)[0][0] if albums else folder.name
    artist = artists.most_common(1)[0][0] if artists else folder.parent.name
    return artist, album


def find_candidates(
    engine: Engine, client: MusicBrainzClient, album_key: str, *, detail: int = DETAIL_LIMIT
) -> list[ScoredCandidate]:
    rows = _album_tracks(engine, album_key)
    local = _local(rows)
    artist, album = _guess(rows)
    candidates = client.search_releases(artist, album)
    # Cheap ranking first, then spend requests on the most promising few.
    ranked = sorted(candidates, key=lambda c: -assess(local, c, None).score)
    out: list[ScoredCandidate] = []
    for i, cand in enumerate(ranked):
        if i < detail:
            cand.release = client.get_release(cand.id)
        a = assess(local, cand, cand.release)
        out.append(ScoredCandidate(cand, a.matched, a.total, cand.release is not None, a.score))
    return sorted(out, key=lambda s: -s.fit)


def _patch_for(
    row: Any, release: Release, remote: ReleaseTrack, fields: Sequence[str]
) -> dict[str, Any]:
    values: dict[str, Any] = {}
    if "ids" in fields:
        values["musicbrainz_albumid"] = release.id
        if remote.recording_id:
            values["musicbrainz_recordingid"] = remote.recording_id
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
    client: MusicBrainzClient,
    album_key: str,
    release_id: str,
    fields: Sequence[str],
) -> tuple[list[TagPatch], Release, int]:
    """Patches that bring one local album in line with a release, the release, and how many of
    the album's tracks could not be matched (those are left alone)."""
    rows = _album_tracks(engine, album_key)
    try:
        release = client.get_release(release_id)
    except ProviderError as exc:
        raise EnrichError(str(exc)) from exc
    mapping = match_tracks(_local(rows), release)
    patches = []
    for row in rows:
        remote = mapping.get(row.id)
        if remote is None:
            continue
        values = _patch_for(row, release, remote, fields)
        if values:
            patches.append(TagPatch(path=Path(os.fspath(row.path)), set=values))
    return patches, release, len(rows) - len(patches)


def _check_fields(fields: Sequence[str]) -> None:
    unknown = set(fields) - set(FIELD_GROUPS)
    if unknown:
        raise EnrichError(f"unknown field group(s): {', '.join(sorted(unknown))}")
    if not fields:
        raise EnrichError("choose at least one thing to take from the release")


def stage_match(
    engine: Engine,
    client: MusicBrainzClient,
    roots: Sequence[Path],
    album_key: str,
    release_id: str,
    fields: Sequence[str],
) -> StagedMatch:
    _check_fields(fields)
    patches, release, unmatched = _album_patches(engine, client, album_key, release_id, fields)
    if not patches:
        raise EnrichError("none of the tracks could be matched to that release")
    cs_id = changes.stage(engine, patches, roots, label=f"MusicBrainz: {release.title}")
    return StagedMatch(cs_id, len(patches), unmatched)


def stage_matches(
    engine: Engine,
    client: MusicBrainzClient,
    roots: Sequence[Path],
    matches: Sequence[tuple[str, str]],
    fields: Sequence[str],
) -> StagedMatch:
    """Several albums at once, as one changeset. `matches` is [(album_key, release_id)]."""
    _check_fields(fields)
    patches: list[TagPatch] = []
    unmatched = 0
    for album_key, release_id in matches:
        album_patches, _, missed = _album_patches(engine, client, album_key, release_id, fields)
        patches += album_patches
        unmatched += missed
    if not patches:
        raise EnrichError("none of the tracks could be matched")
    cs_id = changes.stage(
        engine, patches, roots, label=f"MusicBrainz: {len(matches)} albums (accepted suggestions)"
    )
    return StagedMatch(cs_id, len(patches), unmatched)
