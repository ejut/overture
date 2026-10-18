"""Safety copies of files taken just before Overture rewrites them (`OVERTURE_BACKUP_DIR`).

Undo restores *tags*; a backup restores the whole file, which matters if a bug or a failing disk
ever damages one. Writes replace the file by renaming a new copy over it, so the original inode
survives as long as something else links to it: the backup is a hard link where possible (instant,
no extra copy until the file is rewritten) and a plain copy across filesystems.

Layout: `<backup_dir>/cs000012/<path relative to its library root>`, plus a `manifest.jsonl` that
remembers each file's original absolute path. The first backup of a file in a changeset is kept
(retrying an apply never overwrites it). Old changesets are pruned after `backup_keep_days`.
"""

import json
import os
import shutil
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from overture.config import Settings
from overture.security.paths import PathOutsideRootError, resolve_in_roots

MANIFEST = "manifest.jsonl"


class BackupError(OSError):
    pass


@dataclass(frozen=True)
class BackupInfo:
    changeset_id: int
    files: int
    bytes: int
    newest: float  # unix time


class BackupStore:
    def __init__(self, root: Path, roots: Sequence[Path], keep_days: int = 30) -> None:
        self.root = root
        self._roots = [r.resolve() for r in roots]
        self.keep_days = keep_days

    @classmethod
    def from_settings(cls, settings: Settings) -> "BackupStore | None":
        if settings.backup_dir is None:
            return None
        return cls(settings.backup_dir, settings.library_roots, settings.backup_keep_days)

    def _dir(self, changeset_id: int) -> Path:
        return self.root / f"cs{changeset_id:06d}"

    def _relative(self, path: Path) -> Path:
        resolved = path.resolve()
        for root in self._roots:
            if resolved.is_relative_to(root):
                return root.name / resolved.relative_to(root)
        raise BackupError(f"{path} is outside the library roots")

    def backup(self, changeset_id: int, path: Path) -> Path:
        """Keep a copy of `path` as it is now. Returns the backup path."""
        dest = self._dir(changeset_id) / self._relative(path)
        if dest.exists():
            return dest  # an earlier attempt already saved the true original
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(path, dest)
            except OSError:  # another filesystem, or links unsupported
                tmp = dest.with_name(f".{dest.name}.partial")
                shutil.copy2(path, tmp)
                os.replace(tmp, dest)
            with (self._dir(changeset_id) / MANIFEST).open("a", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(
                        {
                            "rel": str(dest.relative_to(self._dir(changeset_id))),
                            "path": str(path.resolve()),
                        }
                    )
                    + "\n"
                )
        except OSError as exc:
            raise BackupError(f"cannot back up {path}: {exc}") from exc
        return dest

    def entries(self) -> list[BackupInfo]:
        out = []
        for d in sorted(self.root.glob("cs[0-9]*")) if self.root.is_dir() else []:
            files = [f for f in d.rglob("*") if f.is_file() and f.name != MANIFEST]
            if not files:
                continue
            out.append(
                BackupInfo(
                    int(d.name[2:]),
                    len(files),
                    sum(f.stat().st_size for f in files),
                    max(f.stat().st_mtime for f in files),
                )
            )
        return out

    def prune(self, now: float | None = None) -> int:
        """Delete backups taken longer ago than the retention. Returns how many were removed."""
        if self.keep_days <= 0:
            return 0
        cutoff = (now or time.time()) - self.keep_days * 86400
        removed = 0
        for info in self.entries():
            # A hard link shares the original's mtime, so judge by when the backup was taken.
            d = self._dir(info.changeset_id)
            taken = (d / MANIFEST).stat().st_mtime if (d / MANIFEST).exists() else d.stat().st_mtime
            if taken < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                removed += 1
        return removed

    def restore(self, changeset_id: int) -> list[Path]:
        """Put the backed-up files back over the current ones (atomically, one by one)."""
        d = self._dir(changeset_id)
        manifest = d / MANIFEST
        if not manifest.is_file():
            raise BackupError(f"no backup for changeset {changeset_id}")
        restored = []
        for line in manifest.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            source = d / entry["rel"]
            try:
                target = resolve_in_roots(entry["path"], self._roots)
            except PathOutsideRootError as exc:
                raise BackupError(str(exc)) from exc
            tmp = target.with_name(f".overture-restore-{target.name}")
            shutil.copy2(source, tmp)
            os.replace(tmp, target)
            restored.append(target)
        return restored
