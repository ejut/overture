"""MusicBrainz web service client (search releases, fetch a release with its tracks)."""

import json
import re
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

from overture.providers.base import Candidate, ProviderError, Release, ReleaseTrack
from overture.providers.cache import ResponseCache
from overture.providers.ratelimit import MUSICBRAINZ, RateLimiter

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_MAX_RETRY_WAIT = 5.0
_LUCENE_SPECIAL = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')


def lucene_escape(text: str) -> str:
    """Escape user text for a quoted Lucene phrase."""
    return _LUCENE_SPECIAL.sub(r"\\\1", text)


def _names(credit: list[dict[str, Any]] | None) -> list[str]:
    return [c.get("artist", {}).get("name") or c.get("name", "") for c in credit or [] if c]


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class MusicBrainzClient:
    def __init__(
        self,
        user_agent: str,
        *,
        base_url: str = "https://musicbrainz.org/ws/2",
        cache: ResponseCache | None = None,
        limiter: RateLimiter = MUSICBRAINZ,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 15.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._sleep = sleep
        self._cache = cache
        self._limiter = limiter
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"User-Agent": user_agent, "Accept": "application/json"},
            transport=transport,
            timeout=timeout,
        )

    def close(self) -> None:
        self._http.close()

    def _get(self, path: str, params: Mapping[str, str]) -> dict[str, Any]:
        key = f"mb:{path}?{json.dumps(dict(params), sort_keys=True)}"
        if self._cache and (hit := self._cache.get(key)) is not None:
            return hit
        response = self._request(path, params)
        if response.status_code in (429, 503):
            raise ProviderError("MusicBrainz is rate limiting us; try again in a minute")
        if response.status_code == 404:
            raise ProviderError("MusicBrainz does not know that release")
        if response.status_code >= 400:
            raise ProviderError(f"MusicBrainz answered HTTP {response.status_code}")
        try:
            body: dict[str, Any] = response.json()
        except ValueError:
            raise ProviderError("MusicBrainz sent an unreadable response") from None
        if self._cache:
            self._cache.put(key, body)
        return body

    def _request(self, path: str, params: Mapping[str, str]) -> httpx.Response:
        """One request, retried once if MusicBrainz asks us to slow down."""
        for attempt in (1, 2):
            self._limiter.wait()
            try:
                response = self._http.get(path, params={**params, "fmt": "json"})
            except httpx.HTTPError as exc:
                raise ProviderError(f"MusicBrainz is unreachable ({type(exc).__name__})") from None
            if response.status_code not in (429, 503) or attempt == 2:
                return response
            retry_after = response.headers.get("retry-after", "")
            self._sleep(min(float(retry_after), _MAX_RETRY_WAIT) if retry_after.isdigit() else 2.0)
        raise AssertionError("unreachable")  # pragma: no cover

    def search_releases(
        self, artist: str, album: str, *, limit: int = 25, year: str | None = None
    ) -> list[Candidate]:
        """Releases matching the album title and artist; `year` restricts to releases dated then
        (MusicBrainz indexes the date's parts, so a bare year matches "1967-12-16")."""
        parts = []
        if album:
            parts.append(f'release:"{lucene_escape(album)}"')
        if artist:
            parts.append(f'artist:"{lucene_escape(artist)}"')
        if not parts:
            return []
        if year and re.fullmatch(r"\d{4}", year):
            parts.append(f"date:{year}")
        body = self._get("/release", {"query": " AND ".join(parts), "limit": str(limit)})
        out = []
        for r in body.get("releases", []):
            out.append(
                Candidate(
                    id=r["id"],
                    title=r.get("title", ""),
                    artists=_names(r.get("artist-credit")),
                    date=r.get("date") or None,
                    country=r.get("country"),
                    track_count=_int(r.get("track-count")) or 0,
                    score=_int(r.get("score")) or 0,
                )
            )
        return out

    def get_release(self, mbid: str) -> Release:
        if not _UUID.match(mbid):
            raise ProviderError("not a MusicBrainz release id")
        body = self._get(f"/release/{mbid}", {"inc": "recordings+artist-credits"})
        tracks: list[ReleaseTrack] = []
        disc_totals: dict[int, int] = {}
        for medium in body.get("media", []):
            disc = _int(medium.get("position")) or 1
            medium_tracks = medium.get("tracks", [])
            disc_totals[disc] = len(medium_tracks)
            for t in medium_tracks:
                recording = t.get("recording") or {}
                tracks.append(
                    ReleaseTrack(
                        disc=disc,
                        number=_int(t.get("position")) or 0,
                        title=t.get("title") or recording.get("title") or "",
                        artists=_names(t.get("artist-credit") or recording.get("artist-credit")),
                        recording_id=recording.get("id"),
                        length_ms=_int(t.get("length") or recording.get("length")),
                    )
                )
        return Release(
            id=body["id"],
            title=body.get("title", ""),
            artists=_names(body.get("artist-credit")),
            date=body.get("date") or None,
            country=body.get("country"),
            tracks=tracks,
            disc_totals=disc_totals,
        )
