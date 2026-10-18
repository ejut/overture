"""Background task: scan."""

from typing import Any

from overture.jobs.workers import JobContext
from overture.library.scanner import scan

MAX_REPORTED_ERRORS = 100


def run(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    result = scan(
        ctx.engine,
        ctx.settings.library_roots,
        workers=ctx.settings.scan_workers,
        on_progress=ctx.progress,
    )
    return {
        "added": result.added,
        "updated": result.updated,
        "removed": result.removed,
        "unchanged": result.unchanged,
        "error_count": len(result.errors),
        "errors": [{"path": p, "error": e} for p, e in result.errors[:MAX_REPORTED_ERRORS]],
    }
