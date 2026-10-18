"""Server-sent events stream of a job's progress."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import Engine
from starlette.concurrency import run_in_threadpool

from overture.db.repositories import jobs as repo
from overture.jobs import queue

_HEARTBEAT_EVERY = 15.0


def snapshot(job: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "kind", "status", "progress", "total", "result", "error")
    return {k: job[k] for k in keys}


async def events(engine: Engine, job_id: int, *, interval: float = 0.5) -> AsyncIterator[str]:
    """Yield an SSE `job` event whenever status or progress changes; end when the job does."""
    last: tuple[Any, ...] | None = None
    idle = 0.0
    while True:
        job = await run_in_threadpool(queue.get, engine, job_id)
        if job is None:
            return
        state = (job["status"], job["progress"], job["total"])
        if state != last:
            last, idle = state, 0.0
            yield f"event: job\ndata: {json.dumps(snapshot(job), default=str)}\n\n"
        elif idle >= _HEARTBEAT_EVERY:
            idle = 0.0
            yield ": keep-alive\n\n"
        if job["status"] in repo.TERMINAL:
            return
        await asyncio.sleep(interval)
        idle += interval
