"""Background task: audit."""

from typing import Any

from overture.audit.runner import run_audit
from overture.jobs.workers import JobContext


def run(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    result = run_audit(ctx.engine, on_progress=ctx.progress)
    return {"tracks": result.tracks, "findings": result.findings, "by_check": result.by_check}
