"""Synthetic large-library benchmark. Run with: pytest -m perf -s"""

import os
import shutil
import time
from pathlib import Path

import pytest
from mutagen.flac import FLAC
from mutagen.id3 import ID3, TALB, TIT2, TPE1
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from overture.library import queries
from overture.library.scanner import scan
from tests.conftest import FIXTURES

N_ALBUMS = int(os.environ.get("OVERTURE_PERF_ALBUMS", "1000"))
TRACKS_PER_ALBUM = 10

pytestmark = pytest.mark.perf


def build(root: Path) -> int:
    n = 0
    for a in range(N_ALBUMS):
        folder = root / f"Artist {a % 300}" / f"Album {a}"
        folder.mkdir(parents=True)
        for t in range(TRACKS_PER_ALBUM):
            if a % 2:
                path = folder / f"{t:02}.flac"
                shutil.copy(FIXTURES / "silent.flac", path)
                audio = FLAC(path)
                audio.add_tags()
                audio.update(title=f"Track {t}", artist=f"Artist {a % 300}", album=f"Album {a}")
                audio.save()
            else:
                path = folder / f"{t:02}.mp3"
                shutil.copy(FIXTURES / "silent.mp3", path)
                tags = ID3()
                tags.add(TIT2(encoding=3, text=[f"Track {t}"]))
                tags.add(TPE1(encoding=3, text=[f"Artist {a % 300}"]))
                tags.add(TALB(encoding=3, text=[f"Album {a}"]))
                tags.save(path)
            n += 1
    return n


def test_scale(engine: Engine, tmp_path: Path) -> None:
    root = tmp_path / "music"
    t0 = time.perf_counter()
    total = build(root)
    print(f"\nbuilt {total} files in {time.perf_counter() - t0:.1f}s")

    t0 = time.perf_counter()
    first = scan(engine, [root], workers=4)
    first_s = time.perf_counter() - t0
    print(f"first scan: {first_s:.1f}s ({total / first_s:.0f} files/s), errors={len(first.errors)}")
    assert first.added == total

    t0 = time.perf_counter()
    again = scan(engine, [root], workers=4)
    again_s = time.perf_counter() - t0
    print(f"no-change rescan: {again_s:.2f}s")
    assert again.unchanged == total

    with Session(engine) as s:
        t0 = time.perf_counter()
        pages, cursor = 0, None
        while True:
            page = queries.list_tracks(s, cursor=cursor, limit=100)
            pages += 1
            cursor = page.next_cursor
            if cursor is None:
                break
        print(f"paged all tracks: {pages} pages in {time.perf_counter() - t0:.2f}s")

        t0 = time.perf_counter()
        queries.list_albums(s, limit=100)
        print(f"first albums page: {(time.perf_counter() - t0) * 1000:.0f}ms")
        t0 = time.perf_counter()
        hits = queries.search_tracks(s, "album 99 track")
        print(f"search: {len(hits)} hits in {(time.perf_counter() - t0) * 1000:.0f}ms")

    # Sorted listings: first page, a page deep in the list, and a full walk, per sort order.
    with Session(engine) as s:
        for sort in ("title", "artist", "album"):
            t0 = time.perf_counter()
            first_page = queries.list_tracks(s, limit=100, sort=sort)
            first_ms = (time.perf_counter() - t0) * 1000
            cursor, deep_ms, n = first_page.next_cursor, 0.0, 1
            while cursor is not None and n < 500:
                t0 = time.perf_counter()
                page = queries.list_tracks(s, cursor=cursor, limit=100, sort=sort)
                deep_ms = (time.perf_counter() - t0) * 1000
                cursor = page.next_cursor
                n += 1
            print(f"sort {sort}: first page {first_ms:.0f}ms, page {n} {deep_ms:.0f}ms")

    from overture.audit.runner import run_audit

    t0 = time.perf_counter()
    audit = run_audit(engine)
    print(
        f"audit: {audit.findings} findings over {audit.tracks} tracks "
        f"in {time.perf_counter() - t0:.1f}s"
    )

    assert again_s < first_s
