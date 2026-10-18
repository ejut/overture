import os
import time
from pathlib import Path

import pytest
from sqlalchemy import Engine

from overture.changes import engine as cs
from overture.changes.backup import BackupError, BackupStore
from overture.cli import main
from overture.config import get_settings
from overture.domain.models import TagPatch
from overture.library.scanner import scan
from overture.tagio.registry import read_tags
from tests.conftest import Library


@pytest.fixture
def lib(library: Library, engine: Engine) -> Library:
    library.add("A/1.flac", title="One")
    library.add("A/2.mp3", title="Two")
    scan(engine, [library.root])
    return library


def store(lib: Library, tmp_path: Path, keep: int = 30) -> BackupStore:
    return BackupStore(tmp_path / "backups", [lib.root], keep)


def stage(engine: Engine, lib: Library, *names: str) -> int:
    patches = [TagPatch(path=lib.root / n, set={"title": "New"}) for n in names]
    return cs.stage(engine, patches, [lib.root])


def test_apply_backs_up_the_original_file_byte_for_byte(
    engine: Engine, lib: Library, tmp_path: Path
) -> None:
    f = lib.root / "A/1.flac"
    original = f.read_bytes()
    backups = store(lib, tmp_path)
    cs_id = stage(engine, lib, "A/1.flac")
    assert cs.apply(engine, cs_id, backup=backups).status == "applied"
    assert read_tags(f).title == "New"
    (copy,) = list((tmp_path / "backups" / f"cs{cs_id:06d}").rglob("1.flac"))
    assert copy.read_bytes() == original and read_tags(copy).title == "One"


def test_backup_is_a_hard_link_when_possible(engine: Engine, lib: Library, tmp_path: Path) -> None:
    f = lib.root / "A/1.flac"
    inode = f.stat().st_ino
    backups = store(lib, tmp_path)
    cs.apply(engine, stage(engine, lib, "A/1.flac"), backup=backups)
    (copy,) = list((tmp_path / "backups").rglob("1.flac"))
    assert copy.stat().st_ino == inode and f.stat().st_ino != inode  # the rewrite got a new inode


def test_falls_back_to_copying_across_filesystems(
    engine: Engine, lib: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_link(src: object, dst: object) -> None:
        raise OSError(18, "Invalid cross-device link")

    monkeypatch.setattr(os, "link", no_link)
    f = lib.root / "A/2.mp3"
    original = f.read_bytes()
    cs.apply(engine, stage(engine, lib, "A/2.mp3"), backup=store(lib, tmp_path))
    (copy,) = list((tmp_path / "backups").rglob("2.mp3"))
    assert copy.read_bytes() == original and copy.stat().st_ino != f.stat().st_ino


def test_a_failed_backup_stops_the_write(
    engine: Engine, lib: Library, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backups = store(lib, tmp_path)

    def boom(*a: object, **k: object) -> None:
        raise BackupError("disk full")

    monkeypatch.setattr(backups, "backup", boom)
    f = lib.root / "A/1.flac"
    before = f.read_bytes()
    result = cs.apply(engine, stage(engine, lib, "A/1.flac"), backup=backups)
    assert (result.failed, result.done) == (1, 0) and f.read_bytes() == before


def test_retrying_an_apply_keeps_the_first_original(lib: Library, tmp_path: Path) -> None:
    f = lib.root / "A/1.flac"
    backups = store(lib, tmp_path)
    first = backups.backup(7, f)
    from overture.tagio.registry import write_tags

    write_tags(f, TagPatch(path=f, set={"title": "changed"}))
    assert backups.backup(7, f) == first and read_tags(first).title == "One"


def test_restore_puts_originals_back_and_prune_removes_old_backups(
    engine: Engine, lib: Library, tmp_path: Path
) -> None:
    f1, f2 = lib.root / "A/1.flac", lib.root / "A/2.mp3"
    originals = {f: f.read_bytes() for f in (f1, f2)}
    backups = store(lib, tmp_path, keep=1)
    cs_id = stage(engine, lib, "A/1.flac", "A/2.mp3")
    cs.apply(engine, cs_id, backup=backups)
    assert all(f.read_bytes() != originals[f] for f in (f1, f2))

    infos = backups.entries()
    assert [(i.changeset_id, i.files) for i in infos] == [(cs_id, 2)]
    assert sorted(backups.restore(cs_id)) == sorted([f1.resolve(), f2.resolve()])
    assert all(f.read_bytes() == originals[f] for f in (f1, f2))
    with pytest.raises(BackupError):
        backups.restore(999)

    assert backups.prune() == 0  # too recent
    assert backups.prune(now=time.time() + 3 * 86400) == 1 and backups.entries() == []
    assert store(lib, tmp_path, keep=0).prune(now=time.time() + 10**9) == 0  # 0 = keep forever


def test_paths_outside_the_library_are_refused(lib: Library, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere.flac"
    outside.write_bytes(b"x")
    with pytest.raises(BackupError, match="outside"):
        store(lib, tmp_path).backup(1, outside)


def test_cli_backup_commands(
    engine: Engine,
    lib: Library,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("OVERTURE_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    assert main(["backup", "list"]) == 0 and capsys.readouterr().out == ""
    f = lib.root / "A/1.flac"
    original = f.read_bytes()
    cs_id = stage(engine, lib, "A/1.flac")
    cs.apply(engine, cs_id, backup=BackupStore.from_settings(get_settings()))
    assert main(["backup", "list"]) == 0 and f"changeset {cs_id}" in capsys.readouterr().out
    monkeypatch.setattr("builtins.input", lambda _: "n")
    assert main(["backup", "restore", str(cs_id)]) == 1 and f.read_bytes() != original
    assert main(["backup", "restore", str(cs_id), "--yes"]) == 0 and f.read_bytes() == original
    assert main(["backup", "restore", "999", "--yes"]) == 1
    monkeypatch.delenv("OVERTURE_BACKUP_DIR")
    get_settings.cache_clear()
    assert main(["backup", "list"]) == 1


def test_backups_from_the_job_when_configured(
    client,
    lib: Library,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,  # type: ignore[no-untyped-def]
) -> None:
    from overture.db.engine import get_engine
    from tests.conftest import wait_job

    monkeypatch.setenv("OVERTURE_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    scan(get_engine(), [lib.root])
    r = client.post(
        "/api/changesets",
        json={"patches": [{"path": str(lib.root / "A/1.flac"), "set": {"title": "Via job"}}]},
    )
    cs_id = r.json()["id"]
    wait_job(client, client.post(f"/api/changesets/{cs_id}/apply"))
    assert list((tmp_path / "backups" / f"cs{cs_id:06d}").rglob("1.flac"))
