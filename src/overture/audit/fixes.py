"""Turn audit findings into a staged changeset."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from overture.changes import engine as changes
from overture.db.tables import Track
from overture.domain.models import TagPatch


class NoFixError(changes.ChangesetError):
    """None of the findings has an automatic fix (or its tracks are gone)."""


def stage_fixes(
    engine: Engine, findings: Sequence[Any], roots: Sequence[Path], *, label: str
) -> int:
    merged: dict[int, dict[str, Any]] = {}
    for finding in findings:
        for fix in finding.fix or []:
            entry = merged.setdefault(fix["track_id"], {"set": {}, "clear": set()})
            entry["set"].update(fix["set"])
            entry["clear"].update(fix.get("clear", []))
    if not merged:
        raise NoFixError("these findings have no automatic fix")

    ids = list(merged)
    paths: dict[int, str] = {}
    with engine.connect() as conn:
        for i in range(0, len(ids), 500):
            rows = conn.execute(select(Track.id, Track.path).where(Track.id.in_(ids[i : i + 500])))
            paths.update({tid: p for tid, p in rows})

    patches = []
    for tid, entry in merged.items():
        if tid not in paths:
            continue  # the track vanished since the audit
        clear = [f for f in entry["clear"] if f not in entry["set"]]
        set_ = {f: v for f, v in entry["set"].items() if f not in clear}
        patches.append(TagPatch(path=Path(paths[tid]), set=set_, clear=clear))
    if not patches:
        raise NoFixError("the affected tracks no longer exist; run the audit again")
    return changes.stage(engine, patches, roots, label=label)
