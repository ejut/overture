import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine

from overture.config import Settings
from overture.db.engine import init_db, make_engine
from overture.domain.models import TagPatch
from overture.tagio.registry import write_tags

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def _no_watcher(monkeypatch: pytest.MonkeyPatch) -> None:
    """The app's filesystem watcher and startup scan are opt-in in tests."""
    monkeypatch.setenv("OVERTURE_WATCH_ENABLED", "false")


@pytest.fixture(autouse=True)
def _isolated_data_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Anything that uses get_settings().data_dir (artwork store, thumbnails) stays in tmp."""
    from overture.config import get_settings

    monkeypatch.setenv("OVERTURE_DATA_DIR", str(tmp_path / "appdata"))
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _auth_off_and_fast_hashing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests run without a login unless they opt in, and with cheap password hashes."""
    monkeypatch.setenv("OVERTURE_AUTH_ENABLED", "false")
    monkeypatch.setattr("overture.security.passwords.SCRYPT_N", 2**4)


@pytest.fixture
def flac_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.flac", tmp_path / "song.flac"))


@pytest.fixture
def mp3_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.mp3", tmp_path / "song.mp3"))


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    eng = make_engine(Settings(data_dir=tmp_path / "data"))
    init_db(eng)
    yield eng
    eng.dispose()


class Library:
    """A throwaway music library on disk."""

    def __init__(self, root: Path) -> None:
        self.root = root
        root.mkdir()

    def add(self, rel: str, **tags: object) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(FIXTURES / f"silent{path.suffix}", path)
        if tags:
            write_tags(path, TagPatch(path=path, set=tags))
        return path


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return Library(tmp_path / "music")
