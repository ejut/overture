"""Turn audit findings into a staged changeset."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, select

from overture.artwork.store import ArtworkError, get_store, normalize
from overture.audit.checks import FOLDER_IMAGE, FROM_TRACK
from overture.changes import engine as changes
from overture.db.tables import Track
from overture.domain.models import TagPatch
from overture.tagio.base import TagError
from overture.tagio.registry import read_cover


class NoFixError(changes.ChangesetError):
    """None of the findings has an automatic fix (or its tracks are gone)."""


_FOLDER_NAMES = ("cover", "folder", "front", "album", "albumart")
_FOLDER_EXTS = (".jpg", ".jpeg", ".png")
FOLDER_IMAGE_MAX_PX = 1000


def _folder_image(folder: Path) -> bytes | None:
    """The folder's cover image (normalized to a 1000 px JPEG), if it has one."""
    try:
        names = {e.name.lower(): e for e in folder.iterdir() if e.is_file()}
    except OSError:
        return None
    candidates = [
        names[stem + ext] for stem in _FOLDER_NAMES for ext in _FOLDER_EXTS if stem + ext in names
    ]
    if (
        not candidates
    ):  # no conventional name: a lone image in the folder is almost surely the cover
        images = [
            e
            for n, e in sorted(names.items())
            if n.endswith(_FOLDER_EXTS) and not n.startswith("._")
        ]
        candidates = images if len(images) == 1 else []
    for entry in candidates:
        try:
            return normalize(entry.read_bytes(), max_px=FOLDER_IMAGE_MAX_PX, jpeg=True)
        except (OSError, ArtworkError):
            continue
    return None


class _CoverResolver:
    """Turns the `cover` placeholders of fixes into stored image ids, reading each source once."""

    def __init__(self, paths: dict[int, str], engine: Engine) -> None:
        self._paths = paths
        self._engine = engine
        self._cache: dict[str, str | None] = {}

    def _store(self, key: str, data: bytes | None) -> str | None:
        if key not in self._cache:
            self._cache[key] = get_store().put_validated(data).sha if data else None
        return self._cache[key]

    def resolve(self, track_id: int, marker: str) -> str | None:
        if marker == FOLDER_IMAGE:
            folder = Path(self._paths[track_id]).parent
            key = f"folder:{folder}"
            if key not in self._cache:
                self._store(key, _folder_image(folder))
            return self._cache[key]
        if marker.startswith(FROM_TRACK):
            source = int(marker[len(FROM_TRACK) :])
            key = f"track:{source}"
            if key not in self._cache:
                data = None
                path = self._source_path(source)
                if path:
                    try:
                        found = read_cover(Path(path))
                        data = normalize(found[0]) if found else None
                    except (TagError, OSError, ArtworkError):
                        data = None
                self._store(key, data)
            return self._cache[key]
        return marker  # an ordinary image id

    def _source_path(self, track_id: int) -> str | None:
        with self._engine.connect() as conn:
            return conn.execute(select(Track.path).where(Track.id == track_id)).scalar()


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

    resolver = _CoverResolver(paths, engine)
    patches = []
    vanished = 0
    no_image = 0
    for tid, entry in merged.items():
        if tid not in paths:
            vanished += 1  # the track vanished since the audit
            continue
        if "cover" in entry["set"]:
            cover = resolver.resolve(tid, entry["set"]["cover"])
            if cover is None:
                no_image += 1
                del entry["set"]["cover"]  # no image to use: leave the cover alone
            else:
                entry["set"]["cover"] = cover
        if not entry["set"] and not entry["clear"]:
            continue
        clear = [f for f in entry["clear"] if f not in entry["set"]]
        set_ = {f: v for f, v in entry["set"].items() if f not in clear}
        patches.append(TagPatch(path=Path(paths[tid]), set=set_, clear=clear))
    if not patches:
        if no_image:
            raise NoFixError(
                "There is no cover image to embed: the folders of the affected tracks contain no "
                "cover, folder, front, album or albumart image (.jpg or .png), nor a single "
                "other image. Choose an image for the album in the track editor instead."
            )
        raise NoFixError(
            f"the affected tracks no longer exist ({vanished}); run the audit again"
            if vanished
            else "these findings need no change"
        )
    return changes.stage(engine, patches, roots, label=label)
