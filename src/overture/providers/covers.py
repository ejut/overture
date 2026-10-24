"""Places to find an album's front cover besides the Cover Art Archive: Apple Music (iTunes
catalogue), Deezer and Fanart.tv.

`CoverFinder.find` returns candidates (a source, a label and an image address); `fetch` downloads
one, but only from the hosts these services serve images from, so a response cannot make the server
fetch an arbitrary address."""

import urllib.parse
from dataclasses import dataclass
from typing import Any

import httpx

from overture.artwork.store import MAX_BYTES
from overture.providers.base import ProviderError
from overture.providers.matcher import similarity

# Hosts the images come from (the address's host must end with one of these).
IMAGE_HOSTS = ("mzstatic.com", "dzcdn.net", "deezer.com", "fanart.tv")
MIN_TITLE_SIMILARITY = 0.6
MIN_ARTIST_SIMILARITY = 0.5
PER_SOURCE = 3


@dataclass(frozen=True)
class CoverCandidate:
    source: str  # "Apple Music", "Deezer", "Fanart.tv"
    label: str  # what the service calls it, e.g. "OK Computer by Radiohead"
    url: str


def allowed(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    return parts.scheme == "https" and any(host == h or host.endswith("." + h) for h in IMAGE_HOSTS)


class CoverFinder:
    def __init__(
        self,
        user_agent: str,
        *,
        itunes: bool = True,
        deezer: bool = True,
        fanart_key: str | None = None,
        itunes_url: str = "https://itunes.apple.com",
        deezer_url: str = "https://api.deezer.com",
        fanart_url: str = "https://webservice.fanart.tv",
        transport: httpx.BaseTransport | None = None,
        timeout: float = 15.0,
    ) -> None:
        self._itunes, self._deezer, self._fanart_key = itunes, deezer, fanart_key
        self._urls = {"itunes": itunes_url, "deezer": deezer_url, "fanart": fanart_url}
        self._http = httpx.Client(
            headers={"User-Agent": user_agent, "Accept": "application/json"},
            transport=transport,
            timeout=timeout,
            follow_redirects=False,  # a redirect could leave the allowed hosts
        )

    def close(self) -> None:
        self._http.close()

    def sources(self, release_group_id: str | None = None) -> list[str]:
        out = []
        if self._itunes:
            out.append("Apple Music")
        if self._deezer:
            out.append("Deezer")
        if self._fanart_key and release_group_id:
            out.append("Fanart.tv")
        return out

    def _json(self, url: str, params: dict[str, str | int]) -> dict[str, Any]:
        try:
            response = self._http.get(url, params=params)
        except httpx.HTTPError:
            return {}  # one source being down must not hide the others
        if response.status_code != 200:
            return {}
        try:
            body = response.json()
        except ValueError:
            return {}
        return body if isinstance(body, dict) else {}

    def find(
        self, artist: str, album: str, *, release_group_id: str | None = None
    ) -> list[CoverCandidate]:
        found: list[CoverCandidate] = []
        if self._itunes and album:
            found += self._from_itunes(artist, album)
        if self._deezer and album:
            found += self._from_deezer(artist, album)
        if self._fanart_key and release_group_id:
            found += self._from_fanart(release_group_id)
        unique: dict[str, CoverCandidate] = {}
        for c in found:
            unique.setdefault(c.url, c)
        return list(unique.values())

    def _similar(self, title: str, name: str, artist: str, by: str) -> bool:
        return similarity(title, name) >= MIN_TITLE_SIMILARITY and (
            not artist or similarity(artist, by) >= MIN_ARTIST_SIMILARITY
        )

    def _from_itunes(self, artist: str, album: str) -> list[CoverCandidate]:
        body = self._json(
            f"{self._urls['itunes']}/search",
            {"term": f"{artist} {album}".strip(), "entity": "album", "media": "music", "limit": 8},
        )
        out = []
        for r in body.get("results") or []:
            art = r.get("artworkUrl100") or ""
            if not art or not self._similar(
                album, r.get("collectionName", ""), artist, r.get("artistName", "")
            ):
                continue
            big = art.replace("100x100bb", "1200x1200bb")  # the catalogue renders any size
            out.append(
                CoverCandidate(
                    "Apple Music", f"{r.get('collectionName')} by {r.get('artistName')}", big
                )
            )
        return out[:PER_SOURCE]

    def _from_deezer(self, artist: str, album: str) -> list[CoverCandidate]:
        query = f'album:"{album}"' + (f' artist:"{artist}"' if artist else "")
        body = self._json(f"{self._urls['deezer']}/search/album", {"q": query, "limit": 8})
        out = []
        for r in body.get("data") or []:
            art = r.get("cover_xl") or r.get("cover_big") or ""
            by = (r.get("artist") or {}).get("name", "")
            if art and self._similar(album, r.get("title", ""), artist, by):
                out.append(CoverCandidate("Deezer", f"{r.get('title')} by {by}", art))
        return out[:PER_SOURCE]

    def _from_fanart(self, group_id: str) -> list[CoverCandidate]:
        body = self._json(
            f"{self._urls['fanart']}/v3/music/albums/{group_id}",
            {"api_key": self._fanart_key or ""},
        )
        covers = ((body.get("albums") or {}).get(group_id) or {}).get("albumcover") or []
        covers = sorted(covers, key=lambda c: -int(c.get("likes") or 0))
        return [CoverCandidate("Fanart.tv", "album cover", c["url"]) for c in covers[:PER_SOURCE]]

    def fetch(self, url: str) -> bytes:
        """The image at `url` (one of the addresses `find` returned)."""
        if not allowed(url):
            raise ProviderError("that address is not one of the cover art services")
        try:
            response = self._http.get(url)
        except httpx.HTTPError as exc:
            raise ProviderError(f"could not download the cover ({type(exc).__name__})") from None
        if response.status_code != 200:
            raise ProviderError(f"the cover service answered HTTP {response.status_code}")
        if len(response.content) > MAX_BYTES:
            raise ProviderError("the cover image is too large")
        return response.content
