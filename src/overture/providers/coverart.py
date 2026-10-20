"""Cover Art Archive client: the front cover of a MusicBrainz release (coverartarchive.org)."""

import httpx

from overture.artwork.store import MAX_BYTES
from overture.providers.base import ProviderError

BASE_URL = "https://coverartarchive.org"


class CoverArtClient:
    def __init__(
        self,
        user_agent: str,
        *,
        base_url: str = BASE_URL,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"User-Agent": user_agent},
            transport=transport,
            timeout=timeout,
            follow_redirects=True,  # the archive redirects to the image's real home
        )

    def close(self) -> None:
        self._http.close()

    def front(self, release_id: str, *, size: int = 1200) -> bytes:
        """The release's front cover; the archive keeps 250, 500 and 1200 px versions."""
        try:
            response = self._http.get(f"/release/{release_id}/front-{size}")
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"Cover Art Archive is unreachable ({type(exc).__name__})"
            ) from None
        if response.status_code == 404:
            raise ProviderError("The Cover Art Archive has no front cover for that release")
        if response.status_code >= 400:
            raise ProviderError(f"Cover Art Archive answered HTTP {response.status_code}")
        if len(response.content) > MAX_BYTES:
            raise ProviderError("The cover image is too large")
        return response.content
