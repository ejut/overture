"""In-memory brute-force protection for logins.

Counts failures per (client, username) in a sliding window. In-memory is deliberate: it
resets on restart, which is fine for a single-process self-hosted service, and avoids a
table that an attacker could grow.
"""

import threading
import time
from collections import defaultdict, deque


class LoginThrottle:
    def __init__(
        self, max_failures: int = 5, window: float = 300.0, max_keys: int = 10_000
    ) -> None:
        self._max = max_failures
        self._window = window
        self._max_keys = max_keys
        self._failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: tuple[str, str], now: float) -> deque[float]:
        q = self._failures[key]
        while q and now - q[0] > self._window:
            q.popleft()
        if not q:
            self._failures.pop(key, None)
        return q

    def retry_after(self, client: str, username: str) -> int:
        """Seconds until another attempt is allowed (0 = allowed now)."""
        key = (client, username)
        now = time.monotonic()
        with self._lock:
            q = self._prune(key, now)
            if len(q) < self._max:
                return 0
            return max(1, int(self._window - (now - q[0])) + 1)

    def failure(self, client: str, username: str) -> None:
        key = (client, username)
        now = time.monotonic()
        with self._lock:
            if len(self._failures) >= self._max_keys:
                for k in list(self._failures):
                    self._prune(k, now)
                if len(self._failures) >= self._max_keys:
                    self._failures.clear()  # under flood, forget rather than grow
            self._failures[key].append(now)

    def success(self, client: str, username: str) -> None:
        with self._lock:
            self._failures.pop((client, username), None)
