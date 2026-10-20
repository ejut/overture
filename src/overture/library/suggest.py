"""Typeahead suggestions: artists, albums and songs that fuzzily match what is being typed.

Matching is word by word on accent- and case-insensitive text. A typed word matches a word of the
candidate when it is equal to it, starts it, occurs inside it, or is within one or two typos of it
(or of its beginning, since the last word is usually unfinished). Every typed word must match
something; the score is the average of how well each did, so "beatels" finds The Beatles and
"dark side moon" finds The Dark Side of the Moon.
"""

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from overture.db.tables import Track
from overture.domain.normalize import normalize_key

MIN_SCORE = 0.55
_MAX_TYPOS = 2


def typos(a: str, b: str, limit: int) -> int | None:
    """Edit distance between two words (insert, delete, substitute, swap neighbours), or None when
    it exceeds `limit`."""
    if abs(len(a) - len(b)) > limit:
        return None
    previous = list(range(len(b) + 1))
    before: list[int] = []
    for i, ca in enumerate(a, 1):
        row = [i]
        for j, cb in enumerate(b, 1):
            best = min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                best = min(best, before[j - 2] + 1)
            row.append(best)
        if min(row) > limit:
            return None
        before, previous = previous, row
    return previous[-1] if previous[-1] <= limit else None


def _allowed_typos(word: str) -> int:
    return 0 if len(word) < 3 else 1 if len(word) < 6 else _MAX_TYPOS


def word_score(typed: str, word: str) -> float:
    """How well one typed word matches one candidate word, 0 for no match."""
    if typed == word:
        return 1.0
    if word.startswith(typed):
        return 0.95
    if len(typed) >= 3 and typed in word:
        return 0.7
    k = _allowed_typos(typed)
    if not k:
        return 0.0
    best = 0.0
    for candidate, scale in ((word[: len(typed)], 0.8), (word, 1.0)):
        d = typos(typed, candidate, k)
        if d:
            best = max(best, scale * (0.8 - 0.15 * (d - 1)))
    return best


def text_score(
    typed: list[str], words: list[str], judge: Callable[[str, str], float] = word_score
) -> float:
    """Average of the best match for each typed word, 0 when any typed word matches nothing."""
    total = 0.0
    for t in typed:
        best = max((judge(t, w) for w in words), default=0.0)
        if best == 0.0:
            return 0.0
        total += best
    return total / len(typed)


@dataclass
class Candidate:
    words: list[str]
    shown: str  # the main text, for tie-breaking
    payload: dict[str, object]


def best(typed: list[str], candidates: list[Candidate], limit: int) -> list[dict[str, object]]:
    # Many candidates share words, so each (typed word, word) pair is only judged once.
    memo: dict[tuple[str, str], float] = {}

    def judge(t: str, w: str) -> float:
        key = (t, w)
        if key not in memo:
            memo[key] = word_score(t, w)
        return memo[key]

    scored = []
    for c in candidates:
        s = text_score(typed, c.words, judge)
        if s >= MIN_SCORE:
            # shorter names rank ahead of longer ones with the same score
            scored.append((-s, len(c.shown), c.shown.casefold(), c.payload))
    scored.sort(key=lambda x: x[:3])
    return [x[3] for x in scored[:limit]]


def suggest(
    session: Session, query: str, *, artists: int = 4, albums: int = 4, songs: int = 6
) -> dict[str, list[dict[str, object]]]:
    typed = normalize_key(query).split()
    if not typed:
        return {"artists": [], "albums": [], "songs": []}

    artist_rows = session.execute(
        select(Track.artist_key, func.min(Track.album_artist), func.count())
        .group_by(Track.artist_key)
        .where(Track.artist_key != "")
    )
    album_rows = session.execute(
        select(Track.album_key, func.min(Track.album), func.min(Track.album_artist), func.count())
        .group_by(Track.album_key)
        .where(Track.album != "")
    )
    song_rows = session.execute(
        select(Track.id, Track.title, Track.artist, Track.album, Track.album_key).where(
            Track.title != ""
        )
    )
    return {
        "artists": best(
            typed,
            [
                Candidate(
                    normalize_key(name).split(),
                    name,
                    {"artist_key": key, "name": name, "tracks": n},
                )
                for key, name, n in artist_rows
            ],
            artists,
        ),
        "albums": best(
            typed,
            [
                Candidate(
                    normalize_key(f"{album} {by}").split(),
                    album,
                    {"album_key": key, "album": album, "album_artist": by, "tracks": n},
                )
                for key, album, by, n in album_rows
            ],
            albums,
        ),
        "songs": best(
            typed,
            [
                Candidate(
                    normalize_key(f"{title} {artist}").split(),
                    title,
                    {"id": i, "title": title, "artist": artist, "album": album, "album_key": key},
                )
                for i, title, artist, album, key in song_rows
            ],
            songs,
        ),
    }
