"""Runs all audit checks in one pass over the index and stores the findings."""

from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy import Engine, func, select

from overture.audit.checks import Check, CheckInfo, Finding, Row
from overture.audit.checks.albums import AlbumConsistency, CompilationFlag, TrackNumbers
from overture.audit.checks.artwork import CoverMismatch, MissingCover
from overture.audit.checks.dates import InvalidDate
from overture.audit.checks.duplicates import Duplicates
from overture.audit.checks.missing import missing_checks
from overture.audit.checks.names import ArtistSpelling, GenreSpelling
from overture.audit.checks.whitespace import Whitespace
from overture.db.repositories import audit as repo
from overture.db.tables import Track

ProgressFn = Callable[[int, int], None]


def all_checks() -> list[Check]:
    """Fresh instances (checks hold per-run state)."""
    return [
        *missing_checks(),
        Whitespace(),
        MissingCover(),
        CoverMismatch(),
        InvalidDate(),
        ArtistSpelling(),
        GenreSpelling(),
        AlbumConsistency(),
        TrackNumbers(),
        CompilationFlag(),
        Duplicates(),
    ]


def check_infos() -> list[CheckInfo]:
    return [CheckInfo(c.name, c.title, c.description, c.fixable) for c in all_checks()]


@dataclass
class AuditResult:
    tracks: int = 0
    findings: int = 0
    by_check: dict[str, int] = field(default_factory=dict)


def _row(finding: Finding) -> dict[str, object]:
    return {
        "check_name": finding.check,
        "severity": finding.severity,
        "message": finding.message,
        "fingerprint": finding.fingerprint,
        "track_ids": finding.track_ids,
        "fix": finding.fix,
    }


def run_audit(engine: Engine, *, on_progress: ProgressFn | None = None) -> AuditResult:
    checks = all_checks()
    result = AuditResult()
    rows: list[dict[str, object]] = []

    def collect(findings: object) -> None:
        for f in findings:  # type: ignore[attr-defined]
            rows.append(_row(f))
            result.by_check[f.check] = result.by_check.get(f.check, 0) + 1

    with engine.connect() as conn:
        total = int(conn.execute(select(func.count()).select_from(Track)).scalar_one())
        if on_progress:
            on_progress(0, total)  # so the UI knows the total from the start
        stmt = select(
            Track.id, Track.path, Track.folder, Track.album_key, Track.artist_key, Track.tags
        ).order_by(Track.id)
        for done, r in enumerate(conn.execution_options(yield_per=2000).execute(stmt), 1):
            row = Row(*r)
            for check in checks:
                collect(check.observe(row))
            if on_progress and (done % 1000 == 0 or done == total):
                on_progress(done, total)
        result.tracks = total

    for check in checks:
        collect(check.finish())

    result.findings = len(rows)
    # One short write at the end, so a long audit never holds the database lock.
    with engine.begin() as conn:
        repo.replace_findings(conn, rows)
    return result
