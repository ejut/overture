import threading
import time
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine

from overture.config import Settings
from overture.jobs import queue
from overture.jobs.workers import JobContext, Worker


def wait(
    engine: Engine, job_id: int, *, until: tuple[str, ...] = ("succeeded", "failed", "cancelled")
) -> dict[str, Any]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        job = queue.get(engine, job_id)
        assert job
        if job["status"] in until:
            return job
        time.sleep(0.01)
    raise AssertionError(f"job stuck: {queue.get(engine, job_id)}")


@pytest.fixture
def started(engine: Engine) -> Iterator[Any]:
    """Start a worker with the given handlers; stopped on teardown."""
    workers: list[Worker] = []

    def start(handlers: dict[str, Any]) -> Worker:
        w = Worker(engine, Settings, handlers, poll_seconds=0.02)
        w.start()
        workers.append(w)
        return w

    yield start
    for w in workers:
        w.stop()


def test_runs_job_and_stores_result_and_progress(engine: Engine, started: Any) -> None:
    def work(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
        for i in range(1, 4):
            ctx.progress(i, 3)
        return {"echo": params["x"]}

    job, created = queue.enqueue(engine, "work", {"x": 7})
    assert created and job["status"] == "queued"
    started({"work": work})
    done = wait(engine, job["id"])
    assert (done["status"], done["result"], done["progress"], done["total"]) == (
        "succeeded",
        {"echo": 7},
        3,
        3,
    )
    assert done["started_at"] and done["finished_at"] and done["attempts"] == 1


def test_failure_is_recorded_and_worker_survives(engine: Engine, started: Any) -> None:
    def boom(ctx: JobContext, params: dict[str, Any]) -> None:
        raise RuntimeError("nope")

    started({"boom": boom, "ok": lambda ctx, params: {}})
    bad = queue.enqueue(engine, "boom")[0]
    unknown = queue.enqueue(engine, "mystery")[0]
    good = queue.enqueue(engine, "ok")[0]
    assert wait(engine, bad["id"])["error"] == "RuntimeError: nope"
    assert "unknown job kind" in wait(engine, unknown["id"])["error"]
    assert wait(engine, good["id"])["status"] == "succeeded"


def test_identical_active_jobs_are_coalesced(engine: Engine) -> None:
    a, created_a = queue.enqueue(engine, "scan")
    b, created_b = queue.enqueue(engine, "scan")
    c, created_c = queue.enqueue(engine, "apply_changeset", {"changeset_id": 1})
    d, created_d = queue.enqueue(engine, "apply_changeset", {"changeset_id": 2})
    assert (created_a, created_b, created_c, created_d) == (True, False, True, True)
    assert a["id"] == b["id"] and len({a["id"], c["id"], d["id"]}) == 3


def test_jobs_run_one_at_a_time_in_order(engine: Engine, started: Any) -> None:
    order: list[int] = []
    running = threading.Semaphore(1)

    def work(ctx: JobContext, params: dict[str, Any]) -> None:
        assert running.acquire(blocking=False), "jobs overlapped"
        order.append(params["n"])
        time.sleep(0.02)
        running.release()

    ids = [queue.enqueue(engine, "w", {"n": n})[0]["id"] for n in range(4)]
    started({"w": work})
    for i in ids:
        wait(engine, i)
    assert order == [0, 1, 2, 3]


def test_cancel_queued_job_never_runs(engine: Engine, started: Any) -> None:
    job = queue.enqueue(engine, "w")[0]
    cancelled = queue.cancel(engine, job["id"])
    assert cancelled and cancelled["status"] == "cancelled"
    ran: list[int] = []
    started({"w": lambda ctx, params: ran.append(1)})
    time.sleep(0.2)
    assert ran == [] and queue.cancel(engine, 999) is None


def test_cancel_running_job_stops_at_next_progress(engine: Engine, started: Any) -> None:
    reached = threading.Event()

    def long(ctx: JobContext, params: dict[str, Any]) -> None:
        for i in range(10_000):
            ctx.progress(i, 10_000)
            if i == 5:
                reached.set()
            time.sleep(0.01)

    job = queue.enqueue(engine, "long")[0]
    started({"long": long})
    assert reached.wait(5)
    queue.cancel(engine, job["id"])
    done = wait(engine, job["id"])
    assert done["status"] == "cancelled" and done["progress"] < 10_000


def test_interrupted_job_is_requeued_then_failed_after_repeats(
    engine: Engine, started: Any
) -> None:
    from overture.db.repositories import jobs as repo

    job = queue.enqueue(engine, "w")[0]
    with engine.begin() as conn:
        repo.claim_next(conn)  # simulates a crash while running
    with engine.begin() as conn:
        assert repo.recover_interrupted(conn, max_attempts=3) == 1
    assert queue.get(engine, job["id"])["status"] == "queued"  # type: ignore[index]
    with engine.begin() as conn:
        repo.claim_next(conn)
        assert repo.recover_interrupted(conn, max_attempts=2) == 1
    final = queue.get(engine, job["id"])
    assert final and final["status"] == "failed" and "interrupted" in final["error"]


def test_scan_task_end_to_end(engine: Engine, started: Any, tmp_path: Any) -> None:
    from overture.jobs.tasks import HANDLERS
    from tests.conftest import Library

    lib = Library(tmp_path / "music")
    lib.add("A/1.flac", title="One")
    w = Worker(engine, lambda: Settings(library_roots=[lib.root]), HANDLERS, poll_seconds=0.02)
    w.start()
    try:
        done = wait(engine, queue.enqueue(engine, "scan")[0]["id"])
        assert done["result"]["added"] == 1
        lib.root.joinpath("A/1.flac").unlink()
        lib.add("B/2.flac")
        lib.root.joinpath("B").rename(lib.root / "A2")
        done = wait(engine, queue.enqueue(engine, "scan")[0]["id"])
        assert (done["result"]["added"], done["result"]["removed"]) == (1, 1)
    finally:
        w.stop()


def test_apply_and_undo_jobs_signal_files_changed(engine: Engine, tmp_path: Any) -> None:
    from overture.changes import engine as cs
    from overture.domain.models import TagPatch
    from overture.jobs.tasks import HANDLERS
    from overture.library.scanner import scan
    from tests.conftest import Library

    lib = Library(tmp_path / "music")
    f = lib.add("A/1.flac", title="One")
    scan(engine, [lib.root])
    cs_id = cs.stage(engine, [TagPatch(path=f, set={"title": "Uno"})], [lib.root])

    signals: list[int] = []
    w = Worker(
        engine, Settings, HANDLERS, poll_seconds=0.02, on_files_changed=lambda: signals.append(1)
    )
    w.start()
    try:
        wait(engine, queue.enqueue(engine, "apply_changeset", {"changeset_id": cs_id})[0]["id"])
        wait(engine, queue.enqueue(engine, "undo_changeset", {"changeset_id": cs_id})[0]["id"])
        scan_job = queue.enqueue(engine, "scan")[0]  # reads only: must not signal
        wait(engine, scan_job["id"])
    finally:
        w.stop()
    assert len(signals) == 2


def test_scan_jobs_distinguish_full_from_incremental(engine: Engine) -> None:
    incremental, _ = queue.enqueue(engine, "scan", {})
    full, created = queue.enqueue(engine, "scan", {"full": True})
    again, created_again = queue.enqueue(engine, "scan", {"full": True})
    assert created and not created_again and full["id"] == again["id"] != incremental["id"]


def test_old_finished_jobs_are_pruned_but_active_ones_never(engine: Engine) -> None:
    from overture.db.repositories import jobs as repo

    ids = [queue.enqueue(engine, "x", {"n": n})[0]["id"] for n in range(12)]
    with engine.begin() as conn:
        for job_id in ids[:10]:
            repo.finish(conn, job_id, "succeeded")
    with engine.begin() as conn:
        assert repo.prune_finished(conn, keep=4) == 6
        assert repo.prune_finished(conn, keep=4) == 0
    remaining = {j["id"] for j in queue.list_jobs(engine, limit=50)}
    assert remaining == set(ids[6:])  # the 4 newest finished ones plus the 2 still queued
