"""Demo mode (OVERTURE_DEMO=true): a public instance with a made-up library.

At start the data folder and the library are wiped and the library is created again from
`catalog.ALBUMS`: silent FLAC files with tags, drawn covers and deliberate flaws. MusicBrainz and
the cover sources are replaced by stand-ins (`providers`). Every `demo_reset_minutes` the library
and the database are put back the same way, so one visitor's edits do not stay for the next.
Settings, accounts and uploads are refused (see `BLOCKED`).
"""

import logging
import shutil
import threading
from importlib import resources
from pathlib import Path

from mutagen.flac import FLAC
from sqlalchemy import Engine, delete

from overture.artwork.store import get_store
from overture.config import Settings
from overture.db import tables
from overture.demo import catalog, covers
from overture.domain.models import TagPatch
from overture.jobs import queue
from overture.tagio.registry import write_tags

log = logging.getLogger(__name__)

# (method, path prefix) that the demo refuses: they change the server, not the made-up library.
BLOCKED = (
    ("PUT", "/api/settings"),
    ("POST", "/api/users"),
    ("PATCH", "/api/users"),
    ("DELETE", "/api/users"),
    ("POST", "/api/auth/password"),
    ("POST", "/api/artwork"),  # uploading or pasting an image
    ("POST", "/api/enrich/identify"),
)
KEEP_TABLES = {"users", "sessions", "app_settings"}


def blocked(method: str, path: str) -> bool:
    return any(method == m and (path == p or path.startswith(p + "/")) for m, p in BLOCKED)


def set_flac_length(path: Path, seconds: int) -> None:
    """Make a silent FLAC report `seconds` of audio: its STREAMINFO block holds the number of
    samples, which is where players and Overture read the length from."""
    data = bytearray(path.read_bytes())
    if data[:4] != b"fLaC" or data[4] & 0x7F != 0:
        raise ValueError(f"{path} does not start with a STREAMINFO block")
    packed = int.from_bytes(data[18:26], "big")
    sample_rate = packed >> 44
    packed = (packed & ~((1 << 36) - 1)) | (seconds * sample_rate)
    data[18:26] = packed.to_bytes(8, "big")
    path.write_bytes(bytes(data))


def _tags(album: catalog.Album, i: int, disc: int, number: int, total: int) -> dict[str, object]:
    flaws = album.flaws
    title = album.tracks[i]
    if catalog.LOWERCASE_TITLES in flaws:
        title = title.lower()
    if catalog.STRAY_SPACES in flaws and i % 2 == 0:
        title = f" {title}  "
    artist = album.artist
    if catalog.ARTIST_TYPO in flaws and i == len(album.tracks) - 1:
        artist = artist.lower()
    album_title = album.title if album.discs == 1 else f"{album.title} [Disc {disc}]"
    tags: dict[str, object] = {
        "title": title,
        "artists": [artist],
        "album": album_title,
        "album_artists": [album.artist],
    }
    if catalog.NO_TRACK_NUMBERS not in flaws:
        tags["track_number"] = number
        tags["track_total"] = total
    if catalog.YEAR_ONLY in flaws:
        tags["date"] = album.year
    elif catalog.MALFORMED_DATE in flaws:
        tags["date"] = album.year  # replaced by a malformed date afterwards, see `seed`
    else:
        tags["date"] = album.date
    if catalog.NO_GENRE not in flaws:
        tags["genres"] = [album.genre]
    return tags


def seed(root: Path) -> int:
    """Create the demo library in `root` (emptied first); returns the number of songs."""
    silent = resources.files("overture.demo").joinpath("silent.flac").read_bytes()
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    store = get_store()
    count = 0
    for album in catalog.ALBUMS:
        cover = None
        if catalog.NO_COVER not in album.flaws:
            cover = store.put(covers.cover(album.artist, album.title))
        per_disc = -(-len(album.tracks) // album.discs)
        for i, seconds in enumerate(album.lengths):
            disc, number = i // per_disc + 1, i % per_disc + 1
            total = min(per_disc, len(album.tracks) - (disc - 1) * per_disc)
            folder = album.title if album.discs == 1 else f"{album.title} [Disc {disc}]"
            path = root / album.artist / folder / f"{number:02d} {album.tracks[i]}.flac"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(silent)
            set_flac_length(path, seconds)
            tags = _tags(album, i, disc, number, total)
            if cover:
                tags["cover"] = cover
            write_tags(path, TagPatch(path=path, set=tags))
            if catalog.MALFORMED_DATE in album.flaws:
                # Overture refuses to write a date like this, so it goes in directly.
                y, m, d = album.date.split("-")
                raw = FLAC(path)  # type: ignore[no-untyped-call]
                raw["date"] = f"{d}.{m}.{y}"
                raw.save()
            count += 1
    return count


def _root(settings: Settings) -> Path:
    return settings.library_roots[0]


def prepare(settings: Settings) -> None:
    """Before the database is opened: start from an empty data folder and a fresh library."""
    data = settings.data_dir
    for name in ("overture.db", "overture.db-wal", "overture.db-shm"):
        (data / name).unlink(missing_ok=True)
    for sub in ("artwork", "trash"):
        shutil.rmtree(data / sub, ignore_errors=True)
    data.mkdir(parents=True, exist_ok=True)
    count = seed(_root(settings))
    log.warning("demo mode: created %d made-up songs in %s", count, _root(settings))


def start(engine: Engine) -> None:
    """After the worker has started: index the library, then look for MusicBrainz matches."""
    queue.enqueue(engine, "scan", {"full": True})
    queue.enqueue(engine, "suggest_matches")


def reset(engine: Engine, settings: Settings) -> bool:
    """Put the library and the database back as they were at start. Skipped (False) while a
    job is running, so a visitor's apply is not cut off half way."""
    from overture.db.repositories import jobs as jobs_repo

    with engine.connect() as conn:
        if jobs_repo.active(conn, tuple(_kinds())):
            return False
    with engine.begin() as conn:
        for table in reversed(tables.Base.metadata.sorted_tables):
            if table.name not in KEEP_TABLES:
                conn.execute(delete(table))
    for sub in ("artwork", "trash"):
        shutil.rmtree(settings.data_dir / sub, ignore_errors=True)
    seed(_root(settings))
    start(engine)
    log.warning("demo mode: library and database reset")
    return True


def _kinds() -> list[str]:
    from overture.jobs.tasks import HANDLERS

    return list(HANDLERS)


class Resetter:
    """Calls `reset` every `minutes` (retrying a minute later while a job runs)."""

    def __init__(self, engine: Engine, settings: Settings, minutes: int) -> None:
        self._engine, self._settings, self._minutes = engine, settings, minutes
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="overture-demo", daemon=True)

    def start(self) -> None:
        if self._minutes > 0:
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        wait = self._minutes * 60.0
        while not self._stop.wait(wait):
            try:
                wait = self._minutes * 60.0 if reset(self._engine, self._settings) else 60.0
            except Exception:  # a failed reset must not end the demo
                log.exception("demo reset failed")
                wait = 60.0
