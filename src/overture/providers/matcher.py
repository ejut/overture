"""Match the tracks of a local album to the tracks of a candidate release."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

from overture.domain.normalize import normalize_key
from overture.providers.base import Candidate, Release, ReleaseTrack

FUZZY_THRESHOLD = 0.85
POSITION_TITLE_THRESHOLD = 0.6


@dataclass(frozen=True)
class LocalTrack:
    id: int
    title: str
    track_number: int | None
    disc_number: int | None


# A guest credit tacked onto a title: "Song (feat. X)", "Song [ft. X]", "Song featuring X".
_CREDIT = re.compile(
    r"\s*[(\[]\s*(?:feat\.?|featuring|ft\.?|with)\s[^)\]]*[)\]]|\s+(?:feat\.?|featuring|ft\.)\s.*$",
    re.IGNORECASE,
)


def without_credit(title: str) -> str:
    """The title without a "(feat. …)" guest credit, which sources often disagree on."""
    return _CREDIT.sub("", title).strip() or title


def similarity(a: str, b: str) -> float:
    """How alike two titles are (0-1); case, accents, punctuation and guest credits are ignored."""
    ka, kb = normalize_key(without_credit(a)), normalize_key(without_credit(b))
    if not ka or not kb:
        return 0.0
    return 1.0 if ka == kb else SequenceMatcher(None, ka, kb).ratio()


def match_tracks(local: Sequence[LocalTrack], release: Release) -> dict[int, ReleaseTrack]:
    """local track id -> release track. Position first (when titles do not contradict it),
    then exact titles, then close titles; every release track is used at most once."""
    remaining = {(t.disc, t.number): t for t in release.tracks}
    matched: dict[int, ReleaseTrack] = {}

    def take(local_track: LocalTrack, remote: ReleaseTrack) -> None:
        matched[local_track.id] = remote
        remaining.pop((remote.disc, remote.number), None)

    # 1. same disc and track number, and the titles do not disagree
    for lt in local:
        if lt.track_number is None:
            continue
        remote = remaining.get((lt.disc_number or 1, lt.track_number))
        if remote and (
            not lt.title or similarity(lt.title, remote.title) >= POSITION_TITLE_THRESHOLD
        ):
            take(lt, remote)

    # 2. identical titles (only when unambiguous among what is left)
    for lt in local:
        if lt.id in matched or not lt.title:
            continue
        same = [r for r in remaining.values() if similarity(lt.title, r.title) == 1.0]
        if len(same) == 1:
            take(lt, same[0])

    # 3. close titles, best first
    pairs = sorted(
        (
            (similarity(lt.title, r.title), lt.id, r)
            for lt in local
            if lt.id not in matched
            for r in remaining.values()
        ),
        key=lambda p: -p[0],
    )
    by_id = {lt.id: lt for lt in local}
    for score, local_id, remote in pairs:
        if score < FUZZY_THRESHOLD:
            break
        if local_id not in matched and (remote.disc, remote.number) in remaining:
            take(by_id[local_id], remote)
    return matched


@dataclass
class Assessment:
    matched: int
    total: int
    count_equal: bool
    score: float  # 0-1, higher is better


def assess(
    local: Sequence[LocalTrack], candidate: Candidate, release: Release | None
) -> Assessment:
    """How well a candidate fits the local album (cheap estimate if the release is not fetched)."""
    count_equal = candidate.track_count == len(local)
    biggest = max(candidate.track_count, len(local), 1)
    count_fit = 1 - abs(candidate.track_count - len(local)) / biggest  # 1 = same size
    if release is None:
        return Assessment(0, len(local), count_equal, 0.5 * candidate.score / 100 + 0.5 * count_fit)
    matched = len(match_tracks(local, release))
    quality = matched / len(local) if local else 0.0
    score = 0.6 * quality + 0.2 * count_fit + 0.2 * candidate.score / 100
    return Assessment(matched, len(local), count_equal, score)
