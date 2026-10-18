"""Background tasks: apply and undo a changeset."""

from typing import Any

from overture.changes import engine as changes
from overture.jobs.workers import JobContext


def _result(run: changes.RunResult) -> dict[str, Any]:
    return {
        "done": run.done,
        "conflicts": run.conflicts,
        "failed": run.failed,
        "status": run.status,
    }


def run_apply(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    return _result(
        changes.apply(
            ctx.engine,
            params["changeset_id"],
            read_only=ctx.settings.read_only,
            on_progress=ctx.progress,
        )
    )


def run_undo(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    return _result(
        changes.undo(
            ctx.engine,
            params["changeset_id"],
            read_only=ctx.settings.read_only,
            on_progress=ctx.progress,
        )
    )
