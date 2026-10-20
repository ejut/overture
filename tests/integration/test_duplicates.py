from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from overture.config import get_settings
from overture.db.engine import get_engine
from overture.library.scanner import scan
from tests.conftest import Library, wait_job


@pytest.fixture
def lib(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Library:
    library = Library(tmp_path / "music")
    for name in ("a.flac", "a copy.flac"):
        library.add(f"Band/LP/{name}", title="Song", artists=["Band"], album="LP")
    library.add("Band/LP/other.flac", title="Other", artists=["Band"], album="LP")
    library.add("Band/Two/x.flac", title="Twice", artists=["Band"], album="Two")
    library.add("Band/Two/y.flac", title="Twice", artists=["Band"], album="Two")
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(library.root))
    get_settings.cache_clear()
    scan(get_engine(), [library.root])
    wait_job(client, client.post("/api/audit/run"))
    return library


def groups(client: TestClient) -> list[dict]:
    return client.get("/api/audit/findings", params={"check": "duplicates"}).json()["items"]


def tracks(client: TestClient) -> list[str]:
    return sorted(t["path"].rsplit("/", 1)[-1] for t in client.get("/api/tracks").json()["items"])


def test_compare_resolve_restore_and_empty(client: TestClient, lib: Library) -> None:
    found = groups(client)
    assert len(found) == 2
    first = next(g for g in found if "Song" in g["message"])

    cmp_ = client.get(f"/api/duplicates/{first['id']}").json()
    assert len(cmp_["copies"]) == 2 and cmp_["suggested_keep"] in {c["id"] for c in cmp_["copies"]}
    keep = cmp_["suggested_keep"]
    other = next(c for c in cmp_["copies"] if c["id"] != keep)

    assert (
        client.post(f"/api/duplicates/{first['id']}/resolve", json={"keep_id": 999}).status_code
        == 422
    )
    r = client.post(f"/api/duplicates/{first['id']}/resolve", json={"keep_id": keep})
    assert r.status_code == 200 and r.json()["moved"] == 1 and r.json()["errors"] == []
    batch = r.json()["batch"]
    assert not Path(other["path"]).exists()  # moved out of the library...
    assert len(tracks(client)) == 4 and len(groups(client)) == 1  # ...and out of the index
    in_trash = client.get("/api/trash").json()
    assert [(b["batch"], [f["path"] for f in b["files"]]) for b in in_trash] == [
        (batch, [other["path"]])
    ]
    assert (get_settings().trash_path / batch).exists()

    restored = client.post(f"/api/trash/{batch}/restore").json()
    assert restored["restored"] == 1 and restored["errors"] == []
    assert Path(other["path"]).exists() and client.get("/api/trash").json() == []
    assert (
        client.post(f"/api/trash/{batch}/restore").json()["restored"] == 0
    )  # nothing left to restore


def test_resolve_all_is_one_restorable_batch_and_purge_deletes(
    client: TestClient, lib: Library
) -> None:
    out = client.post("/api/duplicates/resolve-all").json()
    assert out["findings"] == 2 and out["moved"] == 2 and out["errors"] == []
    assert len(tracks(client)) == 3 and groups(client) == []
    (batch,) = client.get("/api/trash").json()
    trashed = [Path(f["path"]) for f in batch["files"]]
    assert not any(p.exists() for p in trashed)

    assert client.delete(f"/api/trash/{out['batch']}").json() == {"deleted": 2}
    assert client.get("/api/trash").json() == []
    assert client.post(f"/api/trash/{out['batch']}/restore").json()["restored"] == 0


def test_refuses_in_read_only_mode_and_a_trash_inside_the_library(
    client: TestClient, lib: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    gid = groups(client)[0]["id"]
    monkeypatch.setenv("OVERTURE_TRASH_DIR", str(lib.root / ".trash"))
    get_settings.cache_clear()
    r = client.post("/api/duplicates/resolve-all")
    assert r.status_code == 409 and "inside the library" in r.json()["detail"]
    assert len(tracks(client)) == 5

    monkeypatch.setenv("OVERTURE_READ_ONLY", "true")
    get_settings.cache_clear()
    assert client.post("/api/duplicates/resolve-all").status_code == 409
    assert client.post(f"/api/duplicates/{gid}/resolve", json={"keep_id": 1}).status_code == 409
    assert client.get("/api/duplicates/99999").status_code == 404
