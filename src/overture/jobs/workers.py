"""Worker that executes queued jobs.

A single worker thread runs jobs one at a time. That is deliberate: scans, applies and
undos all touch the same files and index, so serializing them is the cheapest way to keep
them from stepping on each other. Cancellation is cooperative, checked whenever a task
reports progress.
"""

import logging
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine

from overture.config import Settings
from overture.db.repositories import jobs as repo
from overture.jobs import queue

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
_PROGRESS_INTERVAL = 0.25


class JobCancelled(Exception):
    pass


@dataclass
class JobContext:
    engine: Engine
    settings: Settings
    job_id: int
    files_changed: Callable[[], None] = lambda: None
    _last: float = 0.0

    def progress(self, done: int, total: int) -> None:
        """Report progress (throttled) and raise JobCancelled if cancellation was requested."""
        now = time.monotonic()
        if done < total and now - self._last < _PROGRESS_INTERVAL:
            return
        self._last = now
        with self.engine.begin() as conn:
            if repo.set_progress(conn, self.job_id, done, total):
                raise JobCancelled


Handler = Callable[[JobContext, dict[str, Any]], dict[str, Any] | None]


class Worker:
    def __init__(
        self,
        engine: Engine,
        settings: Callable[[], Settings],
        handlers: dict[str, Handler],
        *,
        poll_seconds: float = 1.0,
        on_files_changed: Callable[[], None] = lambda: None,
    ) -> None:
        self._engine = engine
        self._settings = settings
        self._handlers = handlers
        self._poll = poll_seconds
        self._on_files_changed = on_files_changed
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="overture-jobs", daemon=True)

    def start(self) -> None:
        with self._engine.begin() as conn:
            recovered = repo.recover_interrupted(conn, MAX_ATTEMPTS)
        if recovered:
            log.warning("requeued %d interrupted job(s)", recovered)
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        queue.wake.set()
        self._thread.join(timeout)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                with self._engine.begin() as conn:
                    job = repo.claim_next(conn)
                if job is None:
                    queue.wake.wait(self._poll)
                    queue.wake.clear()
                    continue
                self._execute(job.id, job.kind, job.params)
            except Exception:  # the loop must survive database hiccups
                log.exception("job worker error")
                self._stop.wait(self._poll)

    def _execute(self, job_id: int, kind: str, params: dict[str, Any]) -> None:
        handler = self._handlers.get(kind)
        status, result, error = "succeeded", None, None
        started = time.monotonic()
        log.info("job %d (%s) started", job_id, kind)
        try:
            if handler is None:
                raise LookupError(f"unknown job kind: {kind}")
            result = handler(
                JobContext(self._engine, self._settings(), job_id, self._on_files_changed), params
            )
        except JobCancelled:
            status = "cancelled"
        except Exception as exc:
            log.error("job %d (%s) failed\n%s", job_id, kind, traceback.format_exc())
            status, error = "failed", f"{type(exc).__name__}: {exc}"
        with self._engine.begin() as conn:
            repo.finish(conn, job_id, status, result=result, error=error)
        log.info("job %d (%s) %s in %.1fs", job_id, kind, status, time.monotonic() - started)
        with self._engine.begin() as conn:
            repo.prune_finished(conn)
