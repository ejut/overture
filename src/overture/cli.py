"""Command-line entry point: `overture serve|scan|user|backup`."""

import argparse
import getpass
import sys
from datetime import datetime

from sqlalchemy import Engine

from overture.changes.backup import BackupError, BackupStore
from overture.config import get_settings
from overture.db.engine import get_engine
from overture.library.scanner import ScanError, scan
from overture.security import auth
from overture.security.passwords import WeakPasswordError


def _progress(done: int, total: int) -> None:
    if done == total or done % 200 == 0:
        print(f"\r  reading tags: {done}/{total}", end="", file=sys.stderr, flush=True)
        if done == total:
            print(file=sys.stderr)


def _scan(args: argparse.Namespace) -> int:
    settings = get_settings()
    try:
        result = scan(
            get_engine(),
            settings.library_roots,
            workers=args.workers or settings.scan_workers,
            on_progress=_progress,
            force=args.full,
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


def _read_password(args: argparse.Namespace) -> str:
    if args.password_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat password: "):
        raise auth.AuthError("passwords do not match")
    return first


def _find(engine: Engine, username: str) -> int:
    name = auth.normalize_username(username)
    for row in auth.list_users(engine):
        if row.username == name:
            return int(row.id)
    raise auth.NotFoundError(f"no such user: {name}")


def _user(args: argparse.Namespace) -> int:
    engine = get_engine()
    try:
        if args.action == "list":
            for row in auth.list_users(engine):
                print(f"{row.username}\t{row.role}")
        elif args.action == "add":
            role = "admin" if args.admin else "viewer"
            user = auth.create_user(engine, args.username, _read_password(args), role)
            print(f"created {user.role} {user.username}")
        elif args.action == "passwd":
            auth.set_password(engine, _find(engine, args.username), _read_password(args))
            print("password changed; the user was signed out everywhere")
        elif args.action == "delete":
            auth.delete_user(engine, _find(engine, args.username))
            print("deleted")
    except (auth.AuthError, WeakPasswordError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    uvicorn.run(
        "overture.main:app", host=args.host, port=args.port, proxy_headers=args.proxy_headers
    )
    return 0


def _backup(args: argparse.Namespace) -> int:
    settings = get_settings()
    store = BackupStore.from_settings(settings)
    if store is None:
        print("backups are off: set OVERTURE_BACKUP_DIR", file=sys.stderr)
        return 1
    try:
        if args.action == "list":
            for info in store.entries():
                when = datetime.fromtimestamp(info.newest).strftime("%Y-%m-%d %H:%M")
                size = f"{info.bytes // 1024} KiB"
                print(f"changeset {info.changeset_id}\t{info.files} files\t{size}\t{when}")
        elif args.action == "prune":
            print(f"removed {store.prune()} old changeset backup(s)")
        elif args.action == "restore":
            if (
                not args.yes
                and input(
                    f"Overwrite the files of changeset {args.changeset} with their backups? [y/N] "
                ).lower()
                != "y"
            ):
                print("cancelled")
                return 1
            restored = store.restore(args.changeset)
            print(f"restored {len(restored)} file(s); run `overture scan` to refresh the index")
    except BackupError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="overture")
    sub = parser.add_subparsers(dest="command", required=True)

    scan_cmd = sub.add_parser("scan", help="index the library (incremental)")
    scan_cmd.add_argument("--workers", type=int, help="tag-reading processes")
    scan_cmd.add_argument(
        "--full", action="store_true", help="re-read every file, not just changed ones"
    )
    scan_cmd.set_defaults(run=_scan)

    user_cmd = sub.add_parser("user", help="manage accounts (works while the server is down)")
    actions = user_cmd.add_subparsers(dest="action", required=True)
    actions.add_parser("list", help="list users")
    add = actions.add_parser("add", help="create a user")
    add.add_argument("username")
    add.add_argument("--admin", action="store_true", help="make the user an administrator")
    passwd = actions.add_parser("passwd", help="reset a password and sign the user out")
    passwd.add_argument("username")
    delete = actions.add_parser("delete", help="delete a user")
    delete.add_argument("username")
    for p in (add, passwd):
        p.add_argument("--password-stdin", action="store_true", help="read the password from stdin")
    user_cmd.set_defaults(run=_user)

    serve_cmd = sub.add_parser(
        "serve", help="run the web server (same as uvicorn overture.main:app)"
    )
    serve_cmd.add_argument("--host", default="127.0.0.1")
    serve_cmd.add_argument("--port", type=int, default=8000)
    serve_cmd.add_argument(
        "--proxy-headers", action="store_true", help="trust X-Forwarded-* from 127.0.0.1"
    )
    serve_cmd.set_defaults(run=_serve)

    backup_cmd = sub.add_parser("backup", help="inspect and restore pre-write file backups")
    b_actions = backup_cmd.add_subparsers(dest="action", required=True)
    b_actions.add_parser("list", help="list backed-up changesets")
    b_actions.add_parser("prune", help="delete backups older than OVERTURE_BACKUP_KEEP_DAYS")
    restore = b_actions.add_parser("restore", help="put a changeset's original files back")
    restore.add_argument("changeset", type=int)
    restore.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    backup_cmd.set_defaults(run=_backup)

    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    raise SystemExit(main())
