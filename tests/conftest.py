import shutil
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Engine

from overture.config import Settings
from overture.db.engine import init_db, make_engine
from overture.domain.models import TagPatch
from overture.tagio.registry import write_tags

FIXTURES = Path(__file__).parent / "fixtures"
# extensions that reuse another format's fixture file
FIXTURE_FOR = {".m4b": ".m4a", ".m4p": ".m4a", ".aif": ".aiff"}


@pytest.fixture(autouse=True)
def _no_watcher(monkeypatch: pytest.MonkeyPatch) -> None:
    """The app's filesystem watcher and startup scan are opt-in in tests."""
    monkeypatch.setenv("OVERTURE_WATCH_ENABLED", "false")


@pytest.fixture(autouse=True)
def _ignore_dotenv(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's own .env (admin account, MusicBrainz address...) must not change test results."""
    from overture.config import Settings, get_settings

    monkeypatch.setitem(Settings.model_config, "env_file", None)
    get_settings.cache_clear()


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
def ogg_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.ogg", tmp_path / "song.ogg"))


@pytest.fixture
def opus_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.opus", tmp_path / "song.opus"))


@pytest.fixture
def m4a_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.m4a", tmp_path / "song.m4a"))


@pytest.fixture
def wav_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.wav", tmp_path / "song.wav"))


@pytest.fixture
def aiff_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.aiff", tmp_path / "song.aiff"))


@pytest.fixture
def wv_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.wv", tmp_path / "song.wv"))


@pytest.fixture
def tta_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.tta", tmp_path / "song.tta"))


@pytest.fixture
def wma_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.wma", tmp_path / "song.wma"))


@pytest.fixture
def mp2_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.mp2", tmp_path / "song.mp2"))


@pytest.fixture
def dsf_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.dsf", tmp_path / "song.dsf"))


@pytest.fixture
def dff_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.dff", tmp_path / "song.dff"))


@pytest.fixture
def m4b_file(tmp_path: Path) -> Path:
    """An audiobook-style extension on a normal M4A stream."""
    return Path(shutil.copy(FIXTURES / "silent.m4a", tmp_path / "song.m4b"))


# Every fixture that yields an empty audio file; shared format tests run against all of them.
AUDIO_FIXTURES = [
    "flac_file",
    "mp3_file",
    "ogg_file",
    "opus_file",
    "m4a_file",
    "wav_file",
    "aiff_file",
    "wv_file",
    "tta_file",
    "wma_file",
    "mp2_file",
    "dsf_file",
    "dff_file",
    "m4b_file",
]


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
        shutil.copy(FIXTURES / f"silent{FIXTURE_FOR.get(path.suffix, path.suffix)}", path)
        if tags:
            write_tags(path, TagPatch(path=path, set=tags))
        return path


@pytest.fixture
def library(tmp_path: Path) -> Library:
    return Library(tmp_path / "music")


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from overture.config import get_settings
    from overture.db.engine import get_engine
    from overture.main import create_app

    monkeypatch.setenv("OVERTURE_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    get_engine.cache_clear()

    with TestClient(create_app()) as c:
        yield c
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()


def wait_job(client: TestClient, response: Response) -> dict:
    assert response.status_code == 202, response.text
    job_id = response.json()["id"]
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed", "cancelled"):
            assert job["status"] == "succeeded", job
            return job
        time.sleep(0.02)
    raise AssertionError("job did not finish")
