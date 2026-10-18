from pathlib import Path

import pytest

from overture.config import Settings


def test_library_roots_comma_separated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", "/music, /more/music")
    assert Settings().library_roots == [Path("/music"), Path("/more/music")]


def test_empty_backup_dir_means_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OVERTURE_BACKUP_DIR", "")
    assert Settings().backup_dir is None
