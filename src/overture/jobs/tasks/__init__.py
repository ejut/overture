"""Job handlers, keyed by job kind."""

from overture.jobs.tasks import apply, scan
from overture.jobs.workers import Handler

HANDLERS: dict[str, Handler] = {
    "scan": scan.run,
    "apply_changeset": apply.run_apply,
    "undo_changeset": apply.run_undo,
}
