"""Move and rename detection.

When a file disappears from one path and a file appears at another in the same pass, we
try to prove they are the same file so the track keeps its row (and id) and staged
changeset edits follow it, instead of being deleted and re-created.

Two kinds of evidence, strongest first, each requiring a *unique* match on both sides
(anything ambiguous is left as a delete plus an add):

1. Same filesystem identity (device + inode), plus the same mtime or size. A plain
   rename or `mv` within one filesystem keeps the inode. The extra check guards against
   an inode being reused by an unrelated new file.
2. Same file name, size and mtime. Covers `mv` across filesystems (copy + delete that
   preserves mtime), where the inode changes but nothing else does.

A file copied without preserving its mtime is indistinguishable from a new file and is
treated as one.
"""

import os
from collections import defaultdict
from collections.abc import Hashable, Mapping, MutableMapping
from typing import Any

from sqlalchemy import Engine

from overture.db.repositories import changesets as changesets_repo
from overture.db.repositories import tracks as repo
from overture.db.repositories.tracks import IndexedRow
from overture.domain.models import TrackTags
from overture.domain.normalize import album_key
from overture.library.fileinfo import FileInfo


def _unique(items: Mapping[str, Any], key: Any) -> dict[Hashable, str]:
    """key(path, value) -> path, only for keys that identify exactly one path."""
    groups: defaultdict[Hashable, list[str]] = defaultdict(list)
    for path, value in items.items():
        k = key(path, value)
        if k is not None:
            groups[k].append(path)
    return {k: paths[0] for k, paths in groups.items() if len(paths) == 1}


def detect_moves(
    removed: Mapping[str, IndexedRow], added: Mapping[str, FileInfo]
) -> dict[str, str]:
    """Pair vanished index rows with new files. Returns {old_path: new_path}."""
    pairs: dict[str, str] = {}

    def inode_key(_: str, v: IndexedRow | FileInfo) -> Hashable | None:
        return (v.device, v.inode) if v.device is not None and v.inode is not None else None

    old_by_inode = _unique(removed, inode_key)
    new_by_inode = _unique(added, inode_key)
    for key, old in old_by_inode.items():
        new = new_by_inode.get(key)
        if new is None:
            continue
        a, b = removed[old], added[new]
        if a.mtime_ns == b.mtime_ns or a.size == b.size:
            pairs[old] = new

    left_old = {p: v for p, v in removed.items() if p not in pairs}
    left_new = {p: v for p, v in added.items() if p not in set(pairs.values())}

    def name_key(path: str, v: IndexedRow | FileInfo) -> Hashable:
        return (os.path.basename(path), v.size, v.mtime_ns)

    old_by_name = _unique(left_old, name_key)
    new_by_name = _unique(left_new, name_key)
    for key, old in old_by_name.items():
        new = new_by_name.get(key)
        if new is not None:
            pairs[old] = new
    return pairs


def relocate(
    engine: Engine,
    indexed: MutableMapping[str, IndexedRow],
    candidates: MutableMapping[str, IndexedRow],
    added: Mapping[str, FileInfo],
) -> dict[str, str]:
    """Detect moves among `candidates` (rows whose file vanished) and `added` (new files),
    apply them to the index and to staged changesets, and update `indexed` / `candidates`
    to match. Returns {old_path: new_path}."""
    pairs = detect_moves(candidates, added)
    if not pairs:
        return pairs

    with engine.begin() as conn:
        tags = repo.tags_for(conn, [candidates[old].id for old in pairs])
        rows = []
        for old, new in pairs.items():
            row, info = candidates[old], added[new]
            folder = os.path.dirname(new)
            rows.append(
                {
                    "b_id": row.id,
                    "b_path": new,
                    "b_folder": folder,
                    "b_album_key": album_key(TrackTags(**tags[row.id]), folder),
                    "b_device": info.device,
                    "b_inode": info.inode,
                }
            )
        repo.move_rows(conn, rows)
        changesets_repo.remap_paths(conn, pairs)

    for old, new in pairs.items():
        row, info = indexed.pop(old), added[new]
        # Keep the old mtime/size: if the file also changed, the ingest that follows re-reads it.
        indexed[new] = row._replace(device=info.device, inode=info.inode)
        del candidates[old]
    return pairs
