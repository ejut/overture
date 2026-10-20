"""Runs all audit checks in one pass over the index and stores the findings."""

import hashlib
from collections.abc import Callable, Iterable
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


def _merge_per_track(findings: list[tuple[str, Finding]]) -> list[Finding]:
    """One finding per album and problem instead of one per track.

    Findings about a single track that read the same ("No cover", "Double space in title") are
    merged for each album, keeping the first track's order. Their fixes are combined, and the
    fingerprint depends only on the check, the album and the message, so dismissals survive."""
    merged: dict[tuple[str, str, str, str], Finding] = {}
    for album_key, f in findings:
        key = (f.check, f.severity, f.message, album_key)
        into = merged.get(key)
        if into is None:
            digest = hashlib.sha1(f.message.encode()).hexdigest()[:10]
            merged[key] = Finding(
                f.check,
                f.severity,
                f.message,
                f"{f.check}:{album_key}:{digest}",
                list(f.track_ids),
                list(f.fix) if f.fix else None,
            )
            continue
        into.track_ids.extend(f.track_ids)
        if f.fix:
            into.fix = [*(into.fix or []), *f.fix]
    return list(merged.values())


def run_audit(engine: Engine, *, on_progress: ProgressFn | None = None) -> AuditResult:
    checks = all_checks()
    result = AuditResult()
    rows: list[dict[str, object]] = []
    per_track: list[tuple[str, Finding]] = []

    def collect(findings: Iterable[Finding], album_key: str | None = None) -> None:
        for f in findings:
            if album_key is not None and len(f.track_ids) == 1:
                per_track.append((album_key, f))  # merged per album once the pass is over
                continue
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
                collect(check.observe(row), row.album_key)
            if on_progress and (done % 1000 == 0 or done == total):
                on_progress(done, total)
        result.tracks = total

    for f in _merge_per_track(per_track):
        collect([f])
    for check in checks:
        collect(check.finish())

    result.findings = len(rows)
    # One short write at the end, so a long audit never holds the database lock.
    with engine.begin() as conn:
        repo.replace_findings(conn, rows)
    return result
