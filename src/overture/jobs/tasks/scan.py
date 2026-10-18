"""Background task: scan."""

from typing import Any

from overture.jobs import queue
from overture.jobs.workers import JobContext
from overture.library.reconcile import reconcile
from overture.library.scanner import ScanResult, scan

MAX_REPORTED_ERRORS = 100


def _summary(result: ScanResult) -> dict[str, Any]:
    return {
        "added": result.added,
        "updated": result.updated,
        "removed": result.removed,
        "moved": result.moved,
        "unchanged": result.unchanged,
        "error_count": len(result.errors),
        "errors": [{"path": p, "error": e} for p, e in result.errors[:MAX_REPORTED_ERRORS]],
    }


def run(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    result = scan(
        ctx.engine,
        ctx.settings.library_roots,
        workers=ctx.settings.scan_workers,
        on_progress=ctx.progress,
        force=bool(params.get("full")),
    )
    return _summary(result)


def run_reconcile(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    out = reconcile(
        ctx.engine,
        ctx.settings.library_roots,
        params["paths"],
        workers=1,  # a few files: a process pool would cost more than it saves
        on_progress=ctx.progress,
    )
    if out.needs_full_scan:
        queue.enqueue(ctx.engine, "scan")
    return {**_summary(out.scan), "escalated_to_scan": out.needs_full_scan}
