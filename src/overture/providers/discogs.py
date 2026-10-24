"""Discogs client (api.discogs.com): releases with label, catalogue number, genres and styles.

Discogs is a second source for the Match dialog, next to MusicBrainz. It offers no MusicBrainz ids,
so only titles, artists, dates, track numbers and genres are taken from it. Requests need a personal
access token and are limited to about 60 a minute.
"""

import json
import re
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from overture.providers.base import Candidate, ProviderError, Release, ReleaseTrack
from overture.providers.cache import ResponseCache
from overture.providers.ratelimit import RateLimiter

BASE_URL = "https://api.discogs.com"
DISCOGS = RateLimiter(1.1)

_SUFFIX = re.compile(r"\s*\(\d+\)$")  # Discogs tells two artists of one name apart as "Name (2)"
_POSITION = re.compile(r"^(?:(\d+)[-.])?(\d+)$")


def _name(raw: str) -> str:
    return _SUFFIX.sub("", raw or "").strip()


def _artists(items: list[dict[str, Any]] | None) -> list[str]:
    names = [_name(a.get("name", "")) for a in items or []]
    return [n for n in names if n and n.lower() != "various"] or [
        _name(a.get("name", "")) for a in items or [] if a.get("name")
    ]


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def parse_tracklist(items: list[dict[str, Any]]) -> tuple[list[ReleaseTrack], dict[int, int]]:
    """Release tracks and the track count per disc from a Discogs tracklist.

    Positions are "3", "2-3" (disc-track), or vinyl sides "A1", "B2". Headings and indexes are
    skipped, and tracks without a plain number are counted in order within their disc."""
    tracks: list[ReleaseTrack] = []
    totals: dict[int, int] = {}
    counter: dict[int, int] = {}
    for item in items:
        if item.get("type_", "track") != "track" or not item.get("title"):
            continue
        position = str(item.get("position") or "").strip()
        m = _POSITION.match(position)
        disc = int(m.group(1)) if m and m.group(1) else 1
        if m and not m.group(1):
            number = int(m.group(2))
        elif m:
            number = int(m.group(2))
        else:
            number = counter.get(disc, 0) + 1  # "A1", "B2", empty: just the next one
        counter[disc] = max(counter.get(disc, 0), number)
        totals[disc] = totals.get(disc, 0) + 1
        tracks.append(
            ReleaseTrack(
                disc=disc,
                number=number,
                title=item["title"].strip(),
                artists=_artists(item.get("artists")),
            )
        )
    return tracks, totals


class DiscogsClient:
    def __init__(
        self,
        user_agent: str,
        token: str,
        *,
        base_url: str = BASE_URL,
        cache: ResponseCache | None = None,
        limiter: RateLimiter = DISCOGS,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 15.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._cache = cache
        self._limiter = limiter
        self._sleep = sleep
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={
                "User-Agent": user_agent,
                "Accept": "application/json",
                "Authorization": f"Discogs token={token}",
            },
            transport=transport,
            timeout=timeout,
        )

    def close(self) -> None:
        self._http.close()

    def _get(self, path: str, params: Mapping[str, str | int] | None = None) -> dict[str, Any]:
        key = f"discogs:{path}?{json.dumps(dict(params or {}), sort_keys=True)}"
        if self._cache and (hit := self._cache.get(key)) is not None:
            return hit
        response = None
        for attempt in (1, 2):
            self._limiter.wait()
            try:
                response = self._http.get(path, params=dict(params or {}))
            except httpx.HTTPError as exc:
                raise ProviderError(f"Discogs is unreachable ({type(exc).__name__})") from None
            if response.status_code != 429 or attempt == 2:
                break
            self._limiter.throttled()
            self._sleep(5)
        assert response is not None
        if response.status_code == 401:
            raise ProviderError("Discogs refused the access token: check it under Settings")
        if response.status_code == 404:
            raise ProviderError("Discogs does not know that one")
        if response.status_code == 429:
            raise ProviderError("Discogs is rate limiting us; try again in a minute")
        if response.status_code >= 400:
            raise ProviderError(f"Discogs answered HTTP {response.status_code}")
        try:
            body: dict[str, Any] = response.json()
        except ValueError:
            raise ProviderError("Discogs sent something that is not JSON") from None
        self._limiter.accepted()
        if self._cache:
            self._cache.put(key, body)
        return body

    def search_releases(
        self, artist: str, album: str, *, limit: int = 25, year: str | None = None
    ) -> list[Candidate]:
        if not (artist or album):
            return []
        params: dict[str, str | int] = {"type": "release", "per_page": min(limit, 50)}
        if artist:
            params["artist"] = artist
        if album:
            params["release_title"] = album
        if year and re.fullmatch(r"\d{4}", year):
            params["year"] = year
        body = self._get("/database/search", params)
        out: list[Candidate] = []
        for r in body.get("results", []):
            title = r.get("title") or ""
            by, _, name = title.partition(" - ")
            if not name:
                by, name = "", title
            out.append(
                Candidate(
                    id=str(r["id"]),
                    title=name.strip(),
                    artists=[_name(by)] if by else [],
                    date=str(r["year"]) if r.get("year") else None,
                    country=r.get("country"),
                    track_count=0,  # not in the search results; filled in from the full release
                    score=_title_score(album, name),
                )
            )
        return out

    def get_release(self, release_id: str) -> Release:
        if not release_id.isdigit():
            raise ProviderError("not a Discogs release id")
        body = self._get(f"/releases/{release_id}")
        tracks, totals = parse_tracklist(body.get("tracklist", []))
        labels = body.get("labels") or []
        date = body.get("released") or (str(body["year"]) if body.get("year") else None)
        if date and not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", date):
            date = date[:4] if re.match(r"\d{4}", date) else None
        if date and date.endswith("-00"):  # Discogs writes unknown parts as 00
            date = date.split("-00")[0]
        return Release(
            id=str(body["id"]),
            title=(body.get("title") or "").strip(),
            artists=_artists(body.get("artists")),
            date=date,
            country=body.get("country"),
            tracks=tracks,
            disc_totals=totals,
            genres=[*(body.get("genres") or []), *(body.get("styles") or [])],
            source="discogs",
            label=_name(labels[0].get("name", "")) if labels else None,
            catalog_number=(labels[0].get("catno") or None) if labels else None,
        )


def _title_score(wanted: str, found: str) -> int:
    from overture.providers.matcher import similarity

    return round(similarity(wanted, found) * 100) if wanted else 50
