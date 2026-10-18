"""Job handlers, keyed by job kind."""

from overture.jobs.tasks import apply, audit, scan
from overture.jobs.workers import Handler

HANDLERS: dict[str, Handler] = {
    "scan": scan.run,
    "reconcile": scan.run_reconcile,
    "apply_changeset": apply.run_apply,
    "undo_changeset": apply.run_undo,
    "audit": audit.run,
}
