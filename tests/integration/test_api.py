from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from overture.config import get_settings


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("OVERTURE_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    from overture.main import create_app

    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


def test_health(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
