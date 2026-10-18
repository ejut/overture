import shutil
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def flac_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.flac", tmp_path / "song.flac"))


@pytest.fixture
def mp3_file(tmp_path: Path) -> Path:
    return Path(shutil.copy(FIXTURES / "silent.mp3", tmp_path / "song.mp3"))
