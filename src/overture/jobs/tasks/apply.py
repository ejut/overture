"""Background tasks: apply and undo a changeset."""

from typing import Any

from overture.changes import engine as changes
from overture.changes.backup import BackupStore
from overture.jobs.workers import JobContext


def _result(run: changes.RunResult) -> dict[str, Any]:
    return {
        "done": run.done,
        "conflicts": run.conflicts,
        "failed": run.failed,
        "status": run.status,
    }


def _run(ctx: JobContext, params: dict[str, Any], *, undo: bool) -> dict[str, Any]:
    try:
        if undo:
            run = changes.undo(
                ctx.engine,
                params["changeset_id"],
                read_only=ctx.settings.read_only,
                on_progress=ctx.progress,
                roots=ctx.settings.library_roots,
            )
        else:
            backup = BackupStore.from_settings(ctx.settings)
            run = changes.apply(
                ctx.engine,
                params["changeset_id"],
                read_only=ctx.settings.read_only,
                on_progress=ctx.progress,
                backup=backup,
                roots=ctx.settings.library_roots,
            )
            if backup:
                backup.prune()
        return _result(run)
    finally:
        # Also after a cancel or failure: some files may already have been written.
        ctx.files_changed()


def run_apply(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    return _run(ctx, params, undo=False)


def run_undo(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    return _run(ctx, params, undo=True)
