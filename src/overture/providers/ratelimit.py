"""Process-wide request spacing (MusicBrainz allows about one request per second)."""

import threading
import time


class RateLimiter:
    """Spaces requests out. When the server pushes back, the spacing grows (up to `ceiling`) and
    shrinks again, a little per answer, once requests are accepted."""

    def __init__(self, min_interval: float = 1.1, *, ceiling: float = 8.0) -> None:
        self._base = min_interval
        self._interval = min_interval
        self._ceiling = max(ceiling, min_interval)
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._next - now
            if delay > 0:
                time.sleep(delay)
                now = time.monotonic()
            self._next = now + self._interval

    @property
    def interval(self) -> float:
        return self._interval

    def throttled(self) -> None:
        """The server asked us to slow down: double the spacing."""
        with self._lock:
            if self._base > 0:  # a limiter without spacing stays off
                self._interval = min(self._ceiling, self._interval * 2)

    def accepted(self) -> None:
        """A request went through: ease back toward the normal spacing."""
        with self._lock:
            if self._interval > self._base:
                self._interval = max(self._base, self._interval * 0.9)


# One limiter for the whole process, whichever client instance makes the call.
MUSICBRAINZ = RateLimiter(1.1)
