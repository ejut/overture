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


def _run(ctx: JobContext, params: dict[str, Any], *, undo: bool) -> dict[str, Any]:
    action = changes.undo if undo else changes.apply
    try:
        return _result(
            action(
                ctx.engine,
                params["changeset_id"],
                read_only=ctx.settings.read_only,
                on_progress=ctx.progress,
            )
        )
    finally:
        # Also after a cancel or failure: some files may already have been written.
        ctx.files_changed()


def run_apply(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    return _run(ctx, params, undo=False)


def run_undo(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    return _run(ctx, params, undo=True)
