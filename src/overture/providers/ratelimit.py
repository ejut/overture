"""Process-wide request spacing (MusicBrainz allows about one request per second)."""

import threading
import time


class RateLimiter:
    def __init__(self, min_interval: float = 1.1) -> None:
        self._interval = min_interval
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


# One limiter for the whole process, whichever client instance makes the call.
MUSICBRAINZ = RateLimiter(1.1)
