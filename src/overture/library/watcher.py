"""Debounced filesystem watcher: keeps the index current when files change outside Overture.

Events become background jobs (never index writes from the watcher thread itself):
a handful of paths queue a `reconcile` job, a flood queues a full `scan`. Overture's own
writes also trigger events, but they find the index already current and cost one stat each.
This does not notify Navidrome; it watches the library itself.
"""

import logging
import os
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

import watchfiles
from sqlalchemy import Engine

from overture.config import Settings
from overture.jobs import queue
from overture.tagio.registry import SUPPORTED_EXTENSIONS

log = logging.getLogger(__name__)

MAX_RECONCILE_PATHS = 1000
_TICK_MS = 30_000  # how often the loop wakes without events (periodic scan, stop checks)


def relevant(paths: Iterable[str]) -> set[str]:
    """Drop existing files that are not audio (covers, .cue, .nfo). Directories and
    vanished paths are kept: either may be a whole album."""
    keep = set()
    for path in paths:
        if os.path.splitext(path)[1].lower() in SUPPORTED_EXTENSIONS or not os.path.isfile(path):
            keep.add(path)
    return keep


def _not_hidden(roots: Sequence[str]) -> Callable[[watchfiles.Change, str], bool]:
    def accept(_change: watchfiles.Change, path: str) -> bool:
        for root in roots:
            if path == root or path.startswith(root.rstrip(os.sep) + os.sep):
                rel = os.path.relpath(path, root)
                return not any(part.startswith(".") for part in Path(rel).parts)
        return True

    return accept


class LibraryWatcher:
    def __init__(
        self,
        roots: Sequence[Path],
        on_changes: Callable[[set[str]], None],
        on_periodic_scan: Callable[[], None] = lambda: None,
        *,
        debounce_seconds: float = 2.0,
        force_polling: bool = False,
        poll_seconds: float = 30.0,
        scan_interval_minutes: int = 0,
    ) -> None:
        self._roots = [str(r.resolve()) for r in roots]
        self._on_changes = on_changes
        self._on_periodic_scan = on_periodic_scan
        self._debounce_ms = int(debounce_seconds * 1000)
        self._force_polling = force_polling
        self._poll_ms = int(poll_seconds * 1000)
        self._interval = scan_interval_minutes * 60
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="overture-watcher", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._thread.join(timeout)

    def _loop(self) -> None:
        last_scan = time.monotonic()
        while not self._stop.is_set():
            try:
                for changes in watchfiles.watch(
                    *self._roots,
                    watch_filter=_not_hidden(self._roots),
                    debounce=self._debounce_ms,
                    stop_event=self._stop,
                    force_polling=self._force_polling,
                    poll_delay_ms=self._poll_ms,
                    rust_timeout=_TICK_MS,
                    yield_on_timeout=True,
                    raise_interrupt=False,
                ):
                    paths = relevant(p for _, p in changes)
                    if paths:
                        self._on_changes(paths)
                    if self._interval and time.monotonic() - last_scan >= self._interval:
                        last_scan = time.monotonic()
                        self._on_periodic_scan()
            except Exception:  # e.g. a root disappeared or inotify limits; retry later
                log.exception("filesystem watcher failed; retrying in 30s")
                self._stop.wait(30)


def enqueue_changes(engine: Engine, paths: set[str]) -> None:
    if len(paths) > MAX_RECONCILE_PATHS:
        queue.enqueue(engine, "scan")
    else:
        queue.enqueue(engine, "reconcile", {"paths": sorted(paths)})


def start_watching(engine: Engine, settings: Settings) -> LibraryWatcher | None:
    """Start the watcher (and catch-up scan) if enabled and the library is reachable."""
    if not settings.watch_enabled:
        return None
    missing = [str(r) for r in settings.library_roots if not r.is_dir()]
    if missing:
        log.warning("filesystem watcher disabled, library root(s) missing: %s", ", ".join(missing))
        return None
    if settings.scan_on_startup:
        queue.enqueue(engine, "scan")  # pick up changes made while Overture was down
    watcher = LibraryWatcher(
        settings.library_roots,
        lambda paths: enqueue_changes(engine, paths),
        lambda: queue.enqueue(engine, "scan") and None,
        debounce_seconds=settings.watch_debounce_seconds,
        force_polling=settings.watch_force_polling,
        poll_seconds=settings.watch_poll_seconds,
        scan_interval_minutes=settings.full_scan_interval_minutes,
    )
    watcher.start()
    return watcher
