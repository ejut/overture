"""Command-line entry point: `overture scan`, `overture user ...`."""

import argparse
import getpass
import sys

from sqlalchemy import Engine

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="overture")
    sub = parser.add_subparsers(dest="command", required=True)

    scan_cmd = sub.add_parser("scan", help="index the library (incremental)")
    scan_cmd.add_argument("--workers", type=int, help="tag-reading processes")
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

    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    raise SystemExit(main())
