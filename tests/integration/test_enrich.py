from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from overture.api.deps import musicbrainz_dep
from overture.config import get_settings
from overture.db.engine import get_engine
from overture.library.scanner import scan
from overture.providers.musicbrainz import MusicBrainzClient
from overture.providers.ratelimit import RateLimiter
from overture.tagio.registry import read_tags
from tests.conftest import Library, wait_job

GOOD = "11111111-1111-4111-8111-111111111111"
BIG = "22222222-2222-4222-8222-222222222222"
TITLES = ["Airbag", "Paranoid Android", "Lucky"]


def release_json(rid: str, titles: list[str], date: str = "1997-06-16") -> dict:  # type: ignore[type-arg]
    return {
        "id": rid,
        "title": "OK Computer",
        "date": date,
        "country": "GB",
        "artist-credit": [{"name": "Radiohead", "artist": {"name": "Radiohead"}}],
        "media": [
            {
                "position": 1,
                "tracks": [
                    {
                        "position": i + 1,
                        "title": t,
                        "recording": {"id": f"00000000-0000-4000-8000-00000000000{i}"},
                        "artist-credit": [{"name": "Radiohead", "artist": {"name": "Radiohead"}}],
                    }
                    for i, t in enumerate(titles)
                ],
            }
        ],
    }


def handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if path.endswith("/release"):
        hits = [
            {
                "id": BIG,
                "score": 100,
                "title": "OK Computer",
                "track-count": 27,
                "date": "2009",
                "artist-credit": [{"artist": {"name": "Radiohead"}}],
            },
            {
                "id": GOOD,
                "score": 90,
                "title": "OK Computer",
                "track-count": 3,
                "date": "1997-06-16",
                "artist-credit": [{"artist": {"name": "Radiohead"}}],
            },
        ]
        return httpx.Response(200, json={"releases": hits})
    if GOOD in path:
        return httpx.Response(200, json=release_json(GOOD, TITLES))
    if BIG in path:
        return httpx.Response(
            200, json=release_json(BIG, [f"Other {i}" for i in range(27)], "2009")
        )
    return httpx.Response(404)


@pytest.fixture
def lib(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Library]:
    library = Library(tmp_path / "music")
    for i, t in enumerate(TITLES):
        library.add(
            f"Radiohead/OK/{i + 1:02d}.flac",
            title=t.lower(),
            artists=["Radiohead"],
            album="OK Computer",
            track_number=i + 1,
        )
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(library.root))
    monkeypatch.setenv("OVERTURE_MUSICBRAINZ_USER_AGENT", "Overture-test/0.1 (me@example.org)")
    get_settings.cache_clear()
    scan(get_engine(), [library.root])
    client.app.dependency_overrides[musicbrainz_dep] = lambda: MusicBrainzClient(  # type: ignore[attr-defined]
        "Overture-test/0.1 (me@example.org)",
        base_url="https://mb.test/ws/2",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(handler),
    )
    yield library
    client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def album_key(c: TestClient) -> str:
    return str(c.get("/api/albums").json()["items"][0]["album_key"])


def test_candidates_are_ranked_by_how_well_the_tracks_match(
    client: TestClient, lib: Library
) -> None:
    found = client.get("/api/enrich/candidates", params={"album_key": album_key(client)}).json()
    assert [c["id"] for c in found] == [GOOD, BIG]  # the 3-track release beats the 27-track one
    good, big = found
    assert (good["matched"], good["total"], good["checked"]) == (3, 3, True)
    assert big["matched"] == 0 and good["fit"] > big["fit"]


def test_stage_ids_only_then_apply(client: TestClient, lib: Library) -> None:
    r = client.post("/api/enrich/stage", json={"album_key": album_key(client), "release_id": GOOD})
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["matched"], body["unmatched"]) == (3, 0)
    wait_job(client, client.post(f"/api/changesets/{body['changeset']['id']}/apply"))
    tags = read_tags(lib.root / "Radiohead/OK/01.flac")
    assert tags.musicbrainz_albumid == GOOD and tags.musicbrainz_recordingid
    assert tags.title == "airbag"  # titles untouched unless asked


def test_stage_selected_fields(client: TestClient, lib: Library) -> None:
    r = client.post(
        "/api/enrich/stage",
        json={
            "album_key": album_key(client),
            "release_id": GOOD,
            "fields": ["title", "date", "numbers", "album_artists"],
        },
    )
    cs = r.json()["changeset"]["id"]
    wait_job(client, client.post(f"/api/changesets/{cs}/apply"))
    tags = read_tags(lib.root / "Radiohead/OK/02.flac")
    assert (tags.title, tags.date, tags.track_number, tags.track_total, tags.album_artists) == (
        "Paranoid Android",
        "1997-06-16",
        2,
        3,
        ["Radiohead"],
    )
    assert tags.musicbrainz_albumid is None  # ids were not requested


def test_stage_errors(client: TestClient, lib: Library) -> None:
    key = album_key(client)
    assert (
        client.post(
            "/api/enrich/stage", json={"album_key": key, "release_id": GOOD, "fields": []}
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/enrich/stage", json={"album_key": key, "release_id": GOOD, "fields": ["nope"]}
        ).status_code
        == 409
    )
    missing = client.post(
        "/api/enrich/stage",
        json={"album_key": key, "release_id": "33333333-3333-4333-8333-333333333333"},
    )
    assert missing.status_code == 409 and "does not know" in missing.json()["detail"]
    assert client.get("/api/enrich/candidates", params={"album_key": "nope"}).status_code == 404


def test_unmatched_tracks_are_left_alone(client: TestClient, lib: Library) -> None:
    lib.add(
        "Radiohead/OK/09.flac",
        title="Hidden Bonus",
        artists=["Radiohead"],
        album="OK Computer",
        track_number=9,
    )
    scan(get_engine(), [lib.root])
    r = client.post(
        "/api/enrich/stage", json={"album_key": album_key(client), "release_id": GOOD}
    ).json()
    assert (r["matched"], r["unmatched"]) == (3, 1)


def test_musicbrainz_needs_contact_details(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.app.dependency_overrides.clear()  # type: ignore[attr-defined]
    for ua in ("Overture/0.1", "Overture/0.1 (you@example.com)"):
        monkeypatch.setenv("OVERTURE_MUSICBRAINZ_USER_AGENT", ua)
        get_settings.cache_clear()
        status = client.get("/api/enrich/status").json()
        assert status["configured"] is False and "contact" in status["message"]
        assert client.get("/api/enrich/candidates", params={"album_key": "x"}).status_code == 409
    monkeypatch.setenv("OVERTURE_MUSICBRAINZ_USER_AGENT", "Overture/0.1 (me@example.org)")
    get_settings.cache_clear()
    status = client.get("/api/enrich/status").json()
    assert (
        status["configured"] and "ids" in status["fields"] and status["default_fields"] == ["ids"]
    )
