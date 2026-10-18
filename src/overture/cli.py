"""Command-line entry point: `overture scan`."""

import argparse
import sys

from overture.config import get_settings
from overture.db.engine import get_engine
from overture.library.scanner import ScanError, scan


def _progress(done: int, total: int) -> None:
    if done == total or done % 200 == 0:
        print(f"\r  reading tags: {done}/{total}", end="", file=sys.stderr, flush=True)
        if done == total:
            print(file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="overture")
    sub = parser.add_subparsers(dest="command", required=True)
    scan_cmd = sub.add_parser("scan", help="index the library (incremental)")
    scan_cmd.add_argument("--workers", type=int, help="tag-reading processes")
    args = parser.parse_args(argv)

    settings = get_settings()
    try:
        result = scan(
            get_engine(),
            settings.library_roots,
            workers=args.workers or settings.scan_workers,
            on_progress=_progress,
        )
    except ScanError as exc:
        print(f"scan refused: {exc}", file=sys.stderr)
        return 1
    print(
        f"added {result.added}, updated {result.updated}, removed {result.removed}, "
        f"moved {result.moved}, unchanged {result.unchanged}, errors {len(result.errors)}"
    )
    for path, message in result.errors:
        print(f"  ! {path}: {message}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
