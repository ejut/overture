"""Bulk lookup: find confident MusicBrainz matches for albums that have no release id yet.

Nothing is written to files. Each confident match becomes a *suggestion* that a person accepts
(which stages an ordinary changeset) or rejects. The job is slow by design (MusicBrainz allows
about one request per second, and judging a match takes a few requests) and resumable: albums
that already have a suggestion are skipped, and responses are cached.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, func, select

from overture.db.repositories import suggestions as repo
from overture.db.tables import Track
from overture.providers.base import ProviderError
from overture.providers.enrich import find_candidates
from overture.providers.musicbrainz import MusicBrainzClient

log = logging.getLogger(__name__)

MIN_TRACKS = 3  # loose singles and two-track EPs are too ambiguous to match unattended
MIN_FIT = 0.9
MIN_LEAD = 0.05  # the best candidate must beat the runner-up by this much
COOLDOWN_SECONDS = 60  # pause after the client has given up on a throttled album
COOLDOWNS = 3  # cool-downs allowed in a row before the job stops
BULK_DETAIL_LIMIT = 2  # candidates fetched in full per album (fewer requests than interactive use)


@dataclass
class SuggestResult:
    albums: int = 0
    suggested: int = 0
    unclear: int = 0
    not_found: int = 0


def _why_unclear(best: Any, runner_up: float, min_fit: float) -> str:
    """The reason the best release was not trusted, in a sentence."""
    c = best.candidate
    if best.matched != best.total:
        return (
            f"The closest release, “{c.title}”, matches only {best.matched} of your "
            f"{best.total} tracks."
        )
    if c.track_count != best.total:
        return (
            f"The closest release, “{c.title}”, has {c.track_count} tracks and you have "
            f"{best.total}, so it may be a different edition."
        )
    if best.fit < min_fit:
        return (
            f"The closest release, “{c.title}”, fits only {best.fit:.0%} (it needs {min_fit:.0%})."
        )
    return (
        f"Two releases fit almost equally well ({best.fit:.0%} and {runner_up:.0%}), "
        "so it is not clear which one is yours."
    )


def _note(
    engine: Engine,
    key: str,
    reason: str,
    detail: str,
    *,
    candidates: int = 0,
    best: Any = None,
    scored: Any = None,
) -> None:
    """Keep the reason an album got no suggestion, for the Matches page."""
    with engine.begin() as conn:
        repo.record_miss(
            conn,
            key,
            reason=reason,
            detail=detail,
            candidates=candidates,
            best_release_id=best.id if best else None,
            best_title=best.title if best else None,
            best_artists=list(best.artists) if best else [],
            best_fit=min(scored.fit, 1.0) if scored else None,
            matched=scored.matched if scored else None,
            total=scored.total if scored else None,
            release_tracks=best.track_count if best else None,
        )


def albums_to_look_up(
    engine: Engine, min_tracks: int = MIN_TRACKS, *, retry: bool = False
) -> list[str]:
    """Albums with a title, no MusicBrainz release id on any track, and no earlier suggestion.

    Albums an earlier lookup already gave up on are left alone unless `retry` is set (a retry is
    worth it after fixing their tags, or when MusicBrainz has gained releases)."""
    mbid = func.json_extract(Track.tags, "$.musicbrainz_albumid")
    stmt = (
        select(Track.album_key)
        .where(Track.album_key.not_like("folder:%"))
        .group_by(Track.album_key)
        .having(func.count() >= min_tracks, func.max(mbid).is_(None))
        .order_by(Track.album_key)
    )
    with engine.connect() as conn:
        known = repo.known_album_keys(conn)
        if not retry:
            known |= repo.missed_album_keys(conn)
        return [k for (k,) in conn.execute(stmt) if k not in known]


def suggest_albums(
    engine: Engine,
    client: MusicBrainzClient,
    *,
    min_fit: float = MIN_FIT,
    on_progress: Callable[[int, int], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    retry: bool = False,
) -> SuggestResult:
    keys = albums_to_look_up(engine, retry=retry)
    result = SuggestResult()
    for i, key in enumerate(keys, 1):
        if on_progress:
            on_progress(i - 1, len(keys))  # also the cancellation point
        result.albums += 1
        found = None
        for cooldown in range(COOLDOWNS + 1):
            try:
                found = find_candidates(engine, client, key, detail=BULK_DETAIL_LIMIT)
                break
            except ProviderError as exc:
                if "unreachable" in str(exc):
                    raise  # stop the whole job; what was found so far is kept
                if "rate limiting" not in str(exc):
                    result.not_found += 1
                    log.info("no usable MusicBrainz result for %s: %s", key, exc)
                    _note(engine, key, "not_found", f"MusicBrainz gave no usable answer: {exc}")
                    break
                if cooldown == COOLDOWNS:
                    raise  # still throttled after several pauses; the job can be resumed later
                log.info("MusicBrainz is throttling us; pausing %s s", COOLDOWN_SECONDS)
                for _ in range(COOLDOWN_SECONDS):
                    sleep(1)
                    if on_progress:
                        on_progress(i - 1, len(keys))  # keeps the job cancellable while waiting
        if found is None:
            continue
        checked = [s for s in found if s.checked]
        if not checked:
            result.not_found += 1
            if found:
                c0 = found[0].candidate
                _note(
                    engine,
                    key,
                    "unclear",
                    f"MusicBrainz offered {len(found)} release(s), but none could be compared "
                    "with your tracks.",
                    candidates=len(found),
                    best=c0,
                )
            else:
                _note(engine, key, "not_found", "MusicBrainz has no release for this album.")
            continue
        best = checked[0]
        runner_up = checked[1].fit if len(checked) > 1 else 0.0
        perfect = best.matched == best.total and best.candidate.track_count == best.total
        if not (perfect and best.fit >= min_fit and best.fit - runner_up >= MIN_LEAD):
            result.unclear += 1
            _note(
                engine,
                key,
                "unclear",
                _why_unclear(best, runner_up, min_fit),
                candidates=len(found),
                best=best.candidate,
                scored=best,
            )
            continue
        c = best.candidate
        with engine.begin() as conn:
            repo.add(
                conn,
                album_key=key,
                album=c.title,
                release_id=c.id,
                release_title=c.title,
                release_artists=c.artists,
                release_date=c.date,
                track_count=c.track_count,
                fit=min(best.fit, 1.0),
            )
            repo.clear_miss(conn, key)
        result.suggested += 1
    if on_progress:
        on_progress(len(keys), len(keys))
    return result
