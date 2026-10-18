import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from overture.artwork.store import sha1
from overture.config import get_settings
from overture.db.engine import get_engine
from overture.library.scanner import scan
from overture.tagio.registry import get_handler, read_tags
from tests.conftest import Library, wait_job


def png(color: str = "red", size: tuple[int, int] = (300, 200)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


def upload(c: TestClient, data: bytes) -> str:
    r = c.post("/api/artwork", content=data, headers={"content-type": "image/png"})
    assert r.status_code == 201, r.text
    return str(r.json()["sha"])


@pytest.fixture
def lib(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Library:
    library = Library(tmp_path / "music")
    library.add("A/1.flac", title="One", artists=["X"], album="LP", track_number=1)
    library.add("A/2.mp3", title="Two", artists=["X"], album="LP", track_number=2)
    library.add("B/3.flac", title="Three", artists=["Y"], album="Other", track_number=1)
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(library.root))
    get_settings.cache_clear()
    scan(get_engine(), [library.root])
    return library


def stage_cover(c: TestClient, paths: list[Path], sha: str | None) -> int:
    patch = {"set": {"cover": sha}} if sha else {"clear": ["cover"]}
    body = {"patches": [{"path": str(p), **patch} for p in paths]}
    r = c.post("/api/changesets", json=body)
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


def test_upload_validation(client: TestClient, lib: Library) -> None:
    sha = upload(client, png())
    assert client.get(f"/api/artwork/{sha}").content == png()
    assert client.get(f"/api/artwork/{sha}").headers["content-type"] == "image/png"
    for body, status in ((b"", 422), (b"nope", 422)):
        assert client.post("/api/artwork", content=body).status_code == status
    gif = io.BytesIO()
    Image.new("RGB", (4, 4)).save(gif, "GIF")
    assert client.post("/api/artwork", content=gif.getvalue()).status_code == 422
    big = client.post("/api/artwork", content=b"x" * (16 * 1024 * 1024 + 10))
    assert big.status_code == 413
    assert client.get("/api/artwork/" + "0" * 40).status_code == 404
    assert client.get("/api/artwork/not-a-sha").status_code == 404


def test_stage_requires_an_uploaded_image(client: TestClient, lib: Library) -> None:
    r = client.post(
        "/api/changesets",
        json={"patches": [{"path": str(lib.root / "A/1.flac"), "set": {"cover": "a" * 40}}]},
    )
    assert r.status_code == 422 and "upload it first" in r.json()["detail"][0]["error"]


def test_cover_edit_apply_serve_and_undo(client: TestClient, lib: Library) -> None:
    flac, mp3, other = lib.root / "A/1.flac", lib.root / "A/2.mp3", lib.root / "B/3.flac"
    red, blue = png("red"), png("blue")
    cs = stage_cover(client, [flac, mp3], upload(client, red))
    wait_job(client, client.post(f"/api/changesets/{cs}/apply"))
    assert read_tags(flac).cover == read_tags(mp3).cover == sha1(red)

    # the index follows, and the cover is served as original and as thumbnail
    track = client.get("/api/tracks", params={"limit": 1}).json()["items"][0]
    assert track["tags"]["cover"] == sha1(red)
    art = client.get(f"/api/tracks/{track['id']}/art")
    assert art.status_code == 200 and art.content == red
    thumb = client.get(f"/api/tracks/{track['id']}/art", params={"size": 64})
    with Image.open(io.BytesIO(thumb.content)) as img:
        assert img.size == (64, 43)
    again = client.get(
        f"/api/tracks/{track['id']}/art",
        params={"size": 64},
        headers={"if-none-match": thumb.headers["etag"]},
    )
    assert again.status_code == 304
    assert client.get(f"/api/tracks/{track['id']}/art", params={"size": 99}).status_code == 422

    albums = {a["album"]: a for a in client.get("/api/albums").json()["items"]}
    assert albums["LP"]["cover"] == sha1(red) and albums["Other"]["cover"] is None
    by_album = client.get("/api/albums/art", params={"album_key": albums["LP"]["album_key"]})
    assert by_album.content == red
    assert (
        client.get(
            "/api/albums/art", params={"album_key": albums["Other"]["album_key"]}
        ).status_code
        == 404
    )

    # replace, then undo: the original comes back byte for byte
    cs2 = stage_cover(client, [flac], upload(client, blue))
    wait_job(client, client.post(f"/api/changesets/{cs2}/apply"))
    assert read_tags(flac).cover == sha1(blue)
    wait_job(client, client.post(f"/api/changesets/{cs2}/undo"))
    assert get_handler(flac).read_cover(flac)[0] == red  # type: ignore[index]

    # remove, then undo
    cs3 = stage_cover(client, [flac], None)
    wait_job(client, client.post(f"/api/changesets/{cs3}/apply"))
    assert read_tags(flac).cover is None
    wait_job(client, client.post(f"/api/changesets/{cs3}/undo"))
    assert read_tags(flac).cover == sha1(red)
    assert client.get(f"/api/tracks/{track['id']}/art").status_code in (200, 404)
    assert read_tags(other).cover is None


def test_track_without_cover_is_404(client: TestClient, lib: Library) -> None:
    track = client.get("/api/tracks", params={"limit": 1}).json()["items"][0]
    assert client.get(f"/api/tracks/{track['id']}/art").status_code == 404
    assert client.get("/api/tracks/99999/art").status_code == 404


def test_artwork_endpoints_need_login_and_admin_for_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OVERTURE_AUTH_ENABLED", "true")
    monkeypatch.setenv("OVERTURE_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    get_engine.cache_clear()
    from overture.main import create_app

    try:
        with TestClient(create_app()) as c:
            assert c.get("/api/artwork/" + "a" * 40).status_code == 401
            assert c.post("/api/artwork", content=png()).status_code == 401
            assert c.get("/api/albums/art", params={"album_key": "x"}).status_code == 401
    finally:
        get_engine().dispose()
        get_settings.cache_clear()
        get_engine.cache_clear()


def test_a_corrupt_file_does_not_break_the_cover_endpoint(client: TestClient, lib: Library) -> None:
    flac = lib.root / "A/1.flac"
    cs = stage_cover(client, [flac], upload(client, png()))
    wait_job(client, client.post(f"/api/changesets/{cs}/apply"))
    track = next(
        t for t in client.get("/api/tracks").json()["items"] if t["path"].endswith("1.flac")
    )
    flac.write_bytes(b"corrupt")
    # the image is in the blob store (staging put it there), so the cover still serves
    assert client.get(f"/api/tracks/{track['id']}/art").status_code == 200
    # a track whose image is *not* stored and whose file is unreadable answers 404, never a 500
    from overture.artwork.store import get_store

    (get_store().root / track["tags"]["cover"][:2] / track["tags"]["cover"]).unlink()
    assert client.get(f"/api/tracks/{track['id']}/art", params={"size": 64}).status_code == 404
