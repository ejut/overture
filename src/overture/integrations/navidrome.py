"""Navidrome (Subsonic API) client and the debounced rescan trigger.

Overture never touches Navidrome's database. After files change on disk it asks Navidrome
to rescan through the Subsonic `startScan` call, which Navidrome serves like any other
client request.
"""

import hashlib
import logging
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from overture.config import Settings

log = logging.getLogger(__name__)

_API_VERSION = "1.16.1"
_CLIENT_NAME = "overture"


class NavidromeError(Exception):
    pass


class NavidromeClient:
    def __init__(
        self,
        url: str,
        user: str,
        password: str,
        *,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._user = user
        self._password = password
        self._http = httpx.Client(
            base_url=url.rstrip("/"), timeout=timeout, transport=transport, follow_redirects=True
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "NavidromeClient | None":
        if not (settings.navidrome_url and settings.navidrome_user and settings.navidrome_password):
            return None
        return cls(settings.navidrome_url, settings.navidrome_user, settings.navidrome_password)

    def close(self) -> None:
        self._http.close()

    def _auth(self) -> dict[str, str]:
        # Subsonic token auth: the password itself is never sent.
        salt = secrets.token_hex(8)
        token = hashlib.md5((self._password + salt).encode(), usedforsecurity=False).hexdigest()
        return {
            "u": self._user,
            "t": token,
            "s": salt,
            "v": _API_VERSION,
            "c": _CLIENT_NAME,
            "f": "json",
        }

    def _call(self, endpoint: str, **params: str) -> dict[str, Any]:
        try:
            response = self._http.get(f"/rest/{endpoint}", params={**self._auth(), **params})
            response.raise_for_status()
            body = response.json()["subsonic-response"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            # Don't leak the request URL: it carries the auth token.
            raise NavidromeError(f"{endpoint}: {type(exc).__name__}") from None
        if body.get("status") != "ok":
            error = body.get("error", {})
            raise NavidromeError(f"{endpoint}: {error.get('message', 'request failed')}")
        return body  # type: ignore[no-any-return]

    def ping(self) -> None:
        self._call("ping")

    def start_scan(self, *, full: bool = False) -> None:
        self._call("startScan", fullScan="true" if full else "false")


@dataclass
class RescanOutcome:
    at: datetime
    ok: bool
    message: str


class RescanNotifier:
    """Coalesces "files changed" signals into a single Navidrome rescan.

    Trailing-edge debounce: the rescan fires `rescan_debounce_seconds` after the last
    request, but never later than `max_wait` after the first one, so a steady stream of
    changes cannot postpone it forever. A no-op when Navidrome is not configured.
    """

    def __init__(
        self,
        settings: Callable[[], Settings],
        *,
        max_wait: float = 60.0,
        client_factory: Callable[
            [Settings], NavidromeClient | None
        ] = NavidromeClient.from_settings,
    ) -> None:
        self._settings = settings
        self._max_wait = max_wait
        self._client_factory = client_factory
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._first: float = 0.0
        self.last: RescanOutcome | None = None

    def request(self) -> None:
        settings = self._settings()
        if self._client_factory(settings) is None:
            return
        now = time.monotonic()
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            else:
                self._first = now
            delay = max(
                0.0, min(settings.rescan_debounce_seconds, self._first + self._max_wait - now)
            )
            self._timer = threading.Timer(delay, self._fire)
            self._timer.daemon = True
            self._timer.start()

    def pending(self) -> bool:
        with self._lock:
            return self._timer is not None

    def rescan_now(self) -> RescanOutcome:
        """Trigger a rescan immediately (also used by the fire timer)."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
        client = self._client_factory(self._settings())
        if client is None:
            outcome = RescanOutcome(datetime.now(UTC), False, "Navidrome is not configured")
        else:
            try:
                client.start_scan()
                outcome = RescanOutcome(datetime.now(UTC), True, "scan started")
            except NavidromeError as exc:
                log.warning("navidrome rescan failed: %s", exc)
                outcome = RescanOutcome(datetime.now(UTC), False, str(exc))
            finally:
                client.close()
        self.last = outcome
        return outcome

    def _fire(self) -> None:
        self.rescan_now()

    def stop(self) -> None:
        """Drop any pending rescan (Navidrome catches up at its next scheduled scan)."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
