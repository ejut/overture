import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from overture.config import Settings
from overture.db.tables import Track
from overture.jobs import queue
from overture.jobs.tasks import HANDLERS
from overture.jobs.workers import Worker
from overture.library.scanner import scan
from overture.library.watcher import (
    LibraryWatcher,
    enqueue_changes,
    relevant,
    start_watching,
)
from tests.conftest import Library


def eventually(cond: Callable[[], Any], timeout: float = 10.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return
        time.sleep(0.05)
    raise AssertionError("condition not met in time")


def test_relevant_filters_non_audio_files_but_keeps_folders_and_vanished(tmp_path: Path) -> None:
    (tmp_path / "cover.jpg").write_bytes(b"x")
    (tmp_path / "a.flac").write_bytes(b"x")
    (tmp_path / "Album.2020").mkdir()
    got = relevant(
        str(tmp_path / n) for n in ("cover.jpg", "a.flac", "Album.2020", "deleted.mp3", "gone")
    )
    assert {Path(p).name for p in got} == {"a.flac", "Album.2020", "deleted.mp3", "gone"}


def test_watcher_reports_real_changes_and_skips_hidden(library: Library) -> None:
    seen: set[str] = set()
    lock = threading.Lock()

    def on_changes(paths: set[str]) -> None:
        with lock:
            seen.update(paths)

    w = LibraryWatcher([library.root], on_changes, debounce_seconds=0.2)
    w.start()
    try:
        time.sleep(0.5)  # let the OS watch establish
        library.add(".hidden/x.flac")
        library.add("Album/song.flac", title="S")
        eventually(lambda: any(p.endswith("song.flac") for p in seen))
    finally:
        w.stop()
    assert not any(".hidden" in p for p in seen)


def test_end_to_end_external_edits_reach_the_index(engine: Engine, library: Library) -> None:
    f = library.add("A/1.flac", title="One")
    scan(engine, [library.root])
    settings = Settings(
        library_roots=[library.root], watch_debounce_seconds=0.2, watch_enabled=True
    )
    worker = Worker(engine, lambda: settings, HANDLERS, poll_seconds=0.05)
    worker.start()
    watcher = start_watching(engine, settings)
    assert watcher is not None

    def titles() -> set[str]:
        with engine.connect() as conn:
            return {t for (t,) in conn.execute(select(Track.title))}

    try:
        time.sleep(0.5)
        library.add("A/2.mp3", title="Two")
        eventually(lambda: titles() == {"One", "Two"})
        f.unlink()
        eventually(lambda: titles() == {"Two"})
    finally:
        watcher.stop()
        worker.stop()


def test_start_watching_is_off_when_disabled_or_root_missing(
    engine: Engine, tmp_path: Path
) -> None:
    assert start_watching(engine, Settings(watch_enabled=False)) is None
    assert (
        start_watching(engine, Settings(library_roots=[tmp_path / "nope"], watch_enabled=True))
        is None
    )
    assert queue.list_jobs(engine) == []


def test_startup_queues_a_catch_up_scan(engine: Engine, library: Library) -> None:
    watcher = start_watching(engine, Settings(library_roots=[library.root], watch_enabled=True))
    assert watcher is not None
    watcher.stop()
    assert [j["kind"] for j in queue.list_jobs(engine)] == ["scan"]


def test_flood_of_paths_becomes_a_full_scan(engine: Engine) -> None:
    enqueue_changes(engine, {f"/m/{i}.flac" for i in range(1001)})
    enqueue_changes(engine, {"/m/a.flac"})
    assert sorted(j["kind"] for j in queue.list_jobs(engine)) == ["reconcile", "scan"]
