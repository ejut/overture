from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from overture.config import get_settings
from overture.db.engine import get_engine
from overture.library.scanner import scan
from tests.conftest import Library


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("OVERTURE_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    get_engine.cache_clear()
    from overture.main import create_app

    with TestClient(create_app()) as c:
        yield c
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()


def test_health(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_browse_and_search(client: TestClient, tmp_path: Path) -> None:
    lib = Library(tmp_path / "music")
    for i in range(5):
        lib.add(f"A/{i}.flac", title=f"Song {i}", artists=["Band"], album="LP", track_number=i + 1)
    scan(get_engine(), [lib.root])

    page = client.get("/api/tracks", params={"limit": 3}).json()
    assert len(page["items"]) == 3 and page["next_cursor"]
    assert page["items"][0]["tags"]["artists"] == ["Band"]
    rest = client.get("/api/tracks", params={"limit": 3, "cursor": page["next_cursor"]}).json()
    assert len(rest["items"]) == 2 and rest["next_cursor"] is None

    albums = client.get("/api/albums").json()["items"]
    assert [(a["album"], a["track_count"]) for a in albums] == [("LP", 5)]

    hits = client.get("/api/search", params={"q": "song 3"}).json()
    assert [h["title"] for h in hits] == ["Song 3"]
    assert client.get("/api/tracks", params={"limit": 9999}).status_code == 422
