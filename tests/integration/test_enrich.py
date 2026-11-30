from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from overture.api.deps import coverart_dep, musicbrainz_dep
from overture.config import get_settings
from overture.db.engine import get_engine
from overture.library.scanner import scan
from overture.providers.coverart import CoverArtClient
from overture.providers.musicbrainz import MusicBrainzClient
from overture.providers.ratelimit import RateLimiter
from overture.tagio.registry import read_tags
from tests.conftest import Library, wait_job

ARTIST = "55555555-5555-4555-8555-555555555555"
ARTIST_JSON = {
    "id": ARTIST,
    "name": "Radiohead",
    "type": "Group",
    "country": "GB",
    "area": {"name": "United Kingdom"},
    "life-span": {"begin": "1985", "ended": False},
    "disambiguation": "",
    "genres": [{"name": "alternative rock", "count": 9}, {"name": "art rock", "count": 20}],
    "relations": [
        {"type": "wikipedia", "url": {"resource": "https://en.wikipedia.org/wiki/Radiohead"}},
        {"type": "official homepage", "url": {"resource": "https://radiohead.com/"}},
        {"type": "wikipedia", "url": {"resource": "https://example.org/second"}},
        {"type": "youtube", "url": {"resource": "https://youtube.com/x"}},
        {"type": "discogs", "url": {"resource": "javascript:alert(1)"}},
    ],
}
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
    if path.endswith("/artist"):
        return httpx.Response(
            200,
            json={
                "artists": [
                    {
                        "id": "44444444-4444-4444-8444-444444444444",
                        "name": "Radiohead Tribute",
                        "score": 100,
                    },
                    {"id": ARTIST, "name": "radiohead", "score": 98},
                ]
            },
        )
    if ARTIST in path:
        return httpx.Response(200, json=ARTIST_JSON)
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


def test_a_release_musicbrainz_will_not_send_is_still_listed_unchecked(
    client: TestClient, lib: Library
) -> None:
    busy = {"retry-after": "1", "x-ratelimit-who": "global"}

    def shedding(request: httpx.Request) -> httpx.Response:
        if BIG in request.url.path:  # this one never comes back
            return httpx.Response(503, headers=busy)
        return handler(request)

    client.app.dependency_overrides[musicbrainz_dep] = lambda: MusicBrainzClient(  # type: ignore[attr-defined]
        "Overture-test/0.1 (me@example.org)",
        base_url="https://mb.test/ws/2",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(shedding),
        sleep=lambda _s: None,
    )
    found = client.get("/api/enrich/candidates", params={"album_key": album_key(client)}).json()
    by_id = {c["id"]: c for c in found}
    assert by_id[GOOD]["checked"] is True and by_id[BIG]["checked"] is False


def test_stage_ids_only_then_apply(client: TestClient, lib: Library) -> None:
    r = client.post("/api/enrich/stage", json={"album_key": album_key(client), "release_id": GOOD})
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["matched"], body["unmatched"]) == (3, 0)
    wait_job(client, client.post(f"/api/changesets/{body['changeset']['id']}/apply"))
    tags = read_tags(lib.root / "Radiohead/OK/01.flac")
    assert tags.musicbrainz_albumid == GOOD and tags.musicbrainz_recordingid
    assert tags.title == "airbag"  # titles untouched unless asked


def test_preview_shows_what_taking_the_fields_would_change(
    client: TestClient, lib: Library
) -> None:
    params = {"album_key": album_key(client), "release_id": GOOD}
    before = client.get("/api/changesets").json()
    r = client.get("/api/enrich/preview", params={**params, "fields": ["title", "numbers", "date"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["tracks"]) == 3 and body["unmatched_remote"] == []
    second = body["tracks"][1]
    assert second["remote"]["title"] == "Paranoid Android"
    changed = {c["field"]: (c["old"], c["new"]) for c in second["changes"]}
    assert changed["title"][1] == "Paranoid Android" and changed["date"][1] == "1997-06-16"
    assert "musicbrainz_albumid" not in changed  # ids were not asked for
    assert client.get("/api/changesets").json() == before  # a preview stages nothing
    comma = client.get("/api/enrich/preview", params={**params, "fields": "ids,title,date"})
    assert comma.status_code == 200, comma.text  # the page sends one comma-separated value
    assert (
        client.get("/api/enrich/preview", params={**params, "fields": ["nope"]}).status_code == 409
    )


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


def test_unmatched_tracks_still_get_the_album_level_tags(client: TestClient, lib: Library) -> None:
    """A split song or a bonus track has no release track to copy from, so it gets only the
    album-level tags: release id, album, album artist, date, and the artist the others share."""
    bonus = lib.add(
        "Radiohead/OK/09.flac",
        title="Hidden Bonus",
        artists=["Wrong"],
        album_artists=["Radiohead"],
        album="OK Computer",
        date="2000",
        track_number=9,
    )
    scan(get_engine(), [lib.root])
    r = client.post(
        "/api/enrich/stage",
        json={
            "album_key": album_key(client),
            "release_id": GOOD,
            "fields": ["ids", "title", "artists", "album", "album_artists", "date", "numbers"],
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["matched"], body["unmatched"]) == (3, 1)
    assert body["changeset"]["counts"] == {"pending": 4}
    wait_job(client, client.post(f"/api/changesets/{body['changeset']['id']}/apply"))
    tags = read_tags(bonus)
    assert (tags.album, tags.date, tags.musicbrainz_albumid) == ("OK Computer", "1997-06-16", GOOD)
    assert tags.album_artists == ["Radiohead"] and tags.artists == [
        "Radiohead"
    ]  # artists matched tracks share
    assert (tags.title, tags.track_number, tags.musicbrainz_recordingid) == (
        "Hidden Bonus",
        9,
        None,
    )


def test_nothing_is_tagged_when_no_track_matches_at_all(client: TestClient, lib: Library) -> None:
    r = client.post(
        "/api/enrich/stage",
        json={"album_key": album_key(client), "release_id": BIG, "fields": ["ids", "album"]},
    )
    assert r.status_code == 409 and "could be matched" in r.json()["detail"]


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
        status["configured"]
        and "ids" in status["fields"]
        and status["default_fields"] == ["ids", "album", "album_artists", "date"]
    )


# ---- bulk suggestions ------------------------------------------------------------------------
from overture.providers import bulk  # noqa: E402


def make_client() -> MusicBrainzClient:
    return MusicBrainzClient(
        "Overture-test/0.1 (me@example.org)",
        base_url="https://mb.test/ws/2",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(handler),
    )


def test_bulk_lookup_creates_a_suggestion_only_for_confident_matches(
    client: TestClient, lib: Library
) -> None:
    # a second album with nothing like it on "MusicBrainz", and a two-track EP below the minimum
    for i in range(3):
        lib.add(
            f"Other/Obscure/{i}.flac",
            title=f"Unknowable {i}",
            artists=["Nobody"],
            album="Obscure",
            track_number=i + 1,
        )
    for i in range(2):
        lib.add(f"Ep/{i}.flac", title=f"Ep {i}", artists=["Short"], album="EP", track_number=i + 1)
    scan(get_engine(), [lib.root])
    assert len(bulk.albums_to_look_up(get_engine())) == 2  # OK Computer and Obscure, not the EP

    progress: list[tuple[int, int]] = []
    result = bulk.suggest_albums(
        get_engine(), make_client(), on_progress=lambda d, t: progress.append((d, t))
    )
    assert (result.albums, result.suggested) == (2, 1) and result.unclear + result.not_found == 1
    assert progress[-1] == (2, 2)

    page = client.get("/api/enrich/suggestions").json()
    (s,) = page["items"]
    assert (s["release_id"], s["album"]) == (GOOD, "OK Computer") and page["counts"] == {"open": 1}
    # the matched album is not looked up again, and neither is the one that found nothing, unless
    # asked to retry (after fixing its tags, say)
    assert bulk.albums_to_look_up(get_engine()) == []
    assert bulk.albums_to_look_up(get_engine(), retry=True) == ["nobody|obscure"]

    state = client.get("/api/enrich/state").json()
    assert (state["albums"], state["matched"], state["suggested_open"]) == (3, 0, 1)
    assert state["tried_not_found"] + state["tried_unclear"] == 1 and state["too_few"] == 1
    assert state["to_look_up"] == 0 and state["tracks_without_id"] == 8

    # the Matches page can say why each of the others has no match
    un = client.get("/api/enrich/unmatched").json()
    by_key = {u["album_key"]: u for u in un["items"]}
    assert un["total"] == 2 and set(by_key) == {"nobody|obscure", "short|ep"}
    assert by_key["nobody|obscure"]["reason"] in {"not_found", "unclear"}
    assert by_key["nobody|obscure"]["detail"]
    assert (
        by_key["short|ep"]["reason"] == "too_few"
        and "Match it by hand" in by_key["short|ep"]["detail"]
    )
    assert (
        client.get("/api/enrich/unmatched", params={"limit": 1}).json()["next_after"]
        == "nobody|obscure"
    )
    assert (
        client.get("/api/enrich/unmatched", params={"after": "nobody|obscure"}).json()["items"][0][
            "album_key"
        ]
        == "short|ep"
    )


def test_accepting_stages_one_changeset_and_rejecting_hides_a_suggestion(
    client: TestClient, lib: Library
) -> None:
    bulk.suggest_albums(get_engine(), make_client())
    (s,) = client.get("/api/enrich/suggestions").json()["items"]
    r = client.post("/api/enrich/suggestions/accept", json={"ids": [s["id"]]})
    assert r.status_code == 201, r.text
    cs = r.json()["changeset"]["id"]
    wait_job(client, client.post(f"/api/changesets/{cs}/apply"))
    assert read_tags(lib.root / "Radiohead/OK/01.flac").musicbrainz_albumid == GOOD
    assert client.get("/api/enrich/suggestions").json()["items"] == []
    assert client.get("/api/enrich/suggestions", params={"status": "accepted"}).json()[
        "counts"
    ] == {"accepted": 1}
    assert (
        client.post("/api/enrich/suggestions/accept", json={"ids": [s["id"]]}).status_code == 404
    )  # already used
    assert client.get("/api/enrich/suggestions", params={"status": "bogus"}).status_code == 422


def test_reject(client: TestClient, lib: Library) -> None:
    bulk.suggest_albums(get_engine(), make_client())
    (s,) = client.get("/api/enrich/suggestions").json()["items"]
    assert client.post("/api/enrich/suggestions/reject", json={"ids": [s["id"]]}).status_code == 204
    assert client.get("/api/enrich/suggestions").json()["items"] == []
    assert bulk.albums_to_look_up(get_engine()) == []  # a rejection is remembered


def test_ambiguous_matches_are_not_suggested(
    client: TestClient, lib: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    def twins(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/release"):
            hits = [
                {
                    "id": i,
                    "score": 100,
                    "title": "OK Computer",
                    "track-count": 3,
                    "artist-credit": [{"artist": {"name": "Radiohead"}}],
                }
                for i in (GOOD, BIG)
            ]
            return httpx.Response(200, json={"releases": hits})
        return httpx.Response(
            200, json=release_json(GOOD if GOOD in request.url.path else BIG, TITLES)
        )

    twin_client = MusicBrainzClient(
        "UA (me@example.org)",
        base_url="https://mb.test/ws/2",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(twins),
    )
    result = bulk.suggest_albums(get_engine(), twin_client)
    assert (result.suggested, result.unclear) == (0, 1)  # two identical candidates: no clear winner
    (note,) = client.get("/api/enrich/unmatched").json()["items"]
    assert note["reason"] == "unclear" and note["best_title"] == "OK Computer"
    assert "equally well" in note["detail"] and note["candidates"] == 2


def test_rate_limit_stops_the_job_but_keeps_earlier_results(
    client: TestClient, lib: Library
) -> None:
    from overture.providers.base import ProviderError

    for i in range(3):
        lib.add(
            f"Zed/Z/{i}.flac",
            title=f"Zed {i}",
            artists=["Zed"],
            album="Zed Album",
            track_number=i + 1,
        )
    scan(get_engine(), [lib.root])
    calls = {"n": 0}

    def flaky(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if "Zed" in str(request.url):
            return httpx.Response(503)
        return handler(request)

    pauses: list[float] = []
    limited = MusicBrainzClient(
        "UA (me@example.org)",
        base_url="https://mb.test/ws/2",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(flaky),
        sleep=lambda s: None,
    )
    with pytest.raises(ProviderError, match="rate"):
        bulk.suggest_albums(get_engine(), limited, sleep=pauses.append)
    assert (
        len(pauses) == bulk.COOLDOWNS * bulk.COOLDOWN_SECONDS
    )  # paused and retried before giving up
    assert len(client.get("/api/enrich/suggestions").json()["items"]) == 1  # OK Computer was kept


def test_suggest_endpoint_queues_a_job_and_needs_contact_details(
    client: TestClient, lib: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    r = client.post("/api/enrich/suggest")
    assert r.status_code == 202 and r.json()["kind"] == "suggest_matches"
    monkeypatch.setenv("OVERTURE_MUSICBRAINZ_USER_AGENT", "Overture/0.1")
    get_settings.cache_clear()
    assert client.post("/api/enrich/suggest").status_code == 409


def test_untagged_album_is_found_via_its_folder_name_and_the_search_can_be_overridden(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    searches: list[str] = []

    def spy(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/release"):
            searches.append(request.url.params["query"])
        return handler(request)

    library = Library(tmp_path / "music")
    for i, t in enumerate(TITLES):
        library.add(
            f"Radiohead - OK Computer (1997) [FLAC]/{i + 1:02d}.flac", title=t, track_number=i + 1
        )
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(library.root))
    monkeypatch.setenv("OVERTURE_MUSICBRAINZ_USER_AGENT", "Overture-test/0.1 (me@example.org)")
    get_settings.cache_clear()
    scan(get_engine(), [library.root])
    client.app.dependency_overrides[musicbrainz_dep] = lambda: MusicBrainzClient(  # type: ignore[attr-defined]
        "UA (me@example.org)",
        base_url="https://mb.test/ws/2",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(spy),
    )
    key = album_key(client)
    assert client.get("/api/enrich/guess", params={"album_key": key}).json() == {
        "artist": "Radiohead",
        "album": "OK Computer",
        "year": "1997",
    }
    found = client.get("/api/enrich/candidates", params={"album_key": key}).json()
    assert (
        found and 'release:"OK Computer"' in searches[-1] and 'artist:"Radiohead"' in searches[-1]
    )

    client.get("/api/enrich/candidates", params={"album_key": key, "artist": "", "album": "Kid A"})
    assert (
        'release:"Kid A"' in searches[-1] and "artist:" not in searches[-1]
    )  # empty artist: unconstrained
    assert client.get("/api/enrich/guess", params={"album_key": "nope"}).status_code == 404
    client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def test_year_hint_finds_and_ranks_the_original_release_first(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Many releases share a title and the local album has an extra (split) track."""
    queries: list[str] = []
    ORIGINAL, REISSUE = (
        "44444444-4444-4444-8444-444444444444",
        "55555555-5555-4555-8555-555555555555",
    )

    def mb(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/release"):
            query = request.url.params["query"]
            queries.append(query)
            if "date:1967" in query:
                hits = [
                    {
                        "id": ORIGINAL,
                        "score": 100,
                        "title": "Sell Out",
                        "date": "1967-12-16",
                        "track-count": 13,
                        "artist-credit": [{"artist": {"name": "The Who"}}],
                    }
                ]
            else:  # the generic search is crowded with reissues and never mentions the original
                hits = [
                    {
                        "id": REISSUE,
                        "score": 100,
                        "title": "Sell Out",
                        "date": "1995",
                        "track-count": 13,
                        "artist-credit": [{"artist": {"name": "The Who"}}],
                    }
                ]
            return httpx.Response(200, json={"releases": hits})
        rid = ORIGINAL if ORIGINAL in path else REISSUE
        return httpx.Response(200, json=release_json(rid, [f"Song {i}" for i in range(13)], "1967"))

    library = Library(tmp_path / "music")
    for i in range(14):  # 13 songs, one of them split in two: 14 local tracks
        library.add(
            f"The Who - Sell Out (1967)/{i + 1:02d}.flac",
            title=f"Song {min(i, 12)}{'b' if i == 13 else ''}",
            track_number=i + 1,
            artists=["The Who"],
        )
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(library.root))
    monkeypatch.setenv("OVERTURE_MUSICBRAINZ_USER_AGENT", "Overture-test/0.1 (me@example.org)")
    get_settings.cache_clear()
    scan(get_engine(), [library.root])
    client.app.dependency_overrides[musicbrainz_dep] = lambda: MusicBrainzClient(  # type: ignore[attr-defined]
        "UA (me@example.org)",
        base_url="https://mb.test/ws/2",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(mb),
    )
    key = album_key(client)
    found = client.get("/api/enrich/candidates", params={"album_key": key}).json()
    assert [c["id"] for c in found][0] == ORIGINAL  # the year search surfaced it and it ranks first
    assert all(c["fit"] <= 1 for c in found)  # the year bonus only orders results, it is not shown
    assert (
        found[0]["matched"] == 13 and found[0]["total"] == 14
    )  # the split track simply stays unmatched
    assert any("date:1967" in q for q in queries)
    no_year = client.get("/api/enrich/candidates", params={"album_key": key, "year": ""}).json()
    assert [c["id"] for c in no_year] == [REISSUE]  # without the year hint the original is missed
    client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def test_default_fields_tag_an_album_that_has_no_album_tag(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Staging with the defaults (no fields given) must give untagged tracks album, album artist,
    date and release id, and leave track-level fields alone."""
    library = Library(tmp_path / "music")
    paths = [
        library.add(
            f"The Who - Sell Out (1967)/{i + 1:02d}.mp3", title=t.lower(), track_number=i + 1
        )
        for i, t in enumerate(TITLES)
    ]
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(library.root))
    monkeypatch.setenv("OVERTURE_MUSICBRAINZ_USER_AGENT", "Overture-test/0.1 (me@example.org)")
    get_settings.cache_clear()
    scan(get_engine(), [library.root])
    client.app.dependency_overrides[musicbrainz_dep] = lambda: MusicBrainzClient(  # type: ignore[attr-defined]
        "UA (me@example.org)",
        base_url="https://mb.test/ws/2",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(handler),
    )
    key = album_key(client)
    r = client.post("/api/enrich/stage", json={"album_key": key, "release_id": GOOD})
    assert r.status_code == 201, r.text
    wait_job(client, client.post(f"/api/changesets/{r.json()['changeset']['id']}/apply"))
    for path, title in zip(paths, TITLES, strict=True):
        tags = read_tags(path)
        assert (tags.album, tags.album_artists, tags.date) == (
            "OK Computer",
            ["Radiohead"],
            "1997-06-16",
        )
        assert (
            tags.musicbrainz_albumid == GOOD and tags.title == title.lower()
        )  # track titles untouched
    albums = client.get("/api/albums").json()["items"]
    assert [(a["album"], a["track_count"]) for a in albums] == [("OK Computer", 3)]
    client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def test_artist_info_matches_by_exact_name_and_keeps_safe_links(
    client: TestClient, lib: Library
) -> None:
    key = client.get("/api/artists").json()["items"][0]["artist_key"]
    info = client.get("/api/enrich/artist", params={"artist_key": key}).json()
    assert info["found"] and info["id"] == ARTIST
    assert (info["type"], info["country"], info["area"], info["begin"]) == (
        "Group",
        "GB",
        "United Kingdom",
        "1985",
    )
    assert info["genres"] == ["art rock", "alternative rock"]
    assert info["links"] == {
        "official homepage": "https://radiohead.com/",
        "wikipedia": "https://en.wikipedia.org/wiki/Radiohead",
    }
    assert client.get("/api/enrich/artist", params={"artist_key": "nobody"}).status_code == 404


def cover_png() -> bytes:
    import io

    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (600, 600), "red").save(out, "PNG")
    return out.getvalue()


def test_cover_art_is_fetched_previewed_and_staged_on_every_track(
    client: TestClient, lib: Library
) -> None:
    def archive(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/release/{GOOD}/front-1200":
            return httpx.Response(200, content=cover_png())
        return httpx.Response(404)

    client.app.dependency_overrides[coverart_dep] = lambda: CoverArtClient(  # type: ignore[attr-defined]
        "Overture-test/0.1 (me@example.org)", transport=httpx.MockTransport(archive)
    )
    fetched = client.post("/api/enrich/cover", params={"release_id": GOOD})
    assert fetched.status_code == 200, fetched.text
    sha = fetched.json()["sha"]
    assert fetched.json()["width"] == 600
    assert client.get(f"/api/artwork/{sha}").status_code == 200  # in the store

    missing = client.post("/api/enrich/cover", params={"release_id": BIG})
    assert missing.status_code == 502 and "no front cover" in missing.text
    assert client.post("/api/enrich/cover", params={"release_id": "../x"}).status_code == 422

    key = album_key(client)
    params = {"album_key": key, "release_id": GOOD, "cover_sha": sha}
    preview = client.get("/api/enrich/preview", params={**params, "fields": "ids"}).json()
    assert all("cover" in {c["field"] for c in t["changes"]} for t in preview["tracks"])

    only_cover = client.post(
        "/api/enrich/stage",
        json={"album_key": key, "release_id": GOOD, "fields": [], "cover_sha": sha},
    )
    assert only_cover.status_code == 201, only_cover.text
    wait_job(client, client.post(f"/api/changesets/{only_cover.json()['changeset']['id']}/apply"))
    assert read_tags(lib.root / "Radiohead/OK/01.flac").cover == sha


def test_cover_archive_server_errors_are_explained(client: TestClient, lib: Library) -> None:
    calls = []

    def broken(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(500, text="<html>500 Internal Server Error</html>")

    client.app.dependency_overrides[coverart_dep] = lambda: CoverArtClient(  # type: ignore[attr-defined]
        "Overture-test/0.1 (me@example.org)", transport=httpx.MockTransport(broken)
    )
    r = client.post("/api/enrich/cover", params={"release_id": GOOD})
    assert r.status_code == 502
    assert "their side" in r.json()["detail"] and "upload" in r.json()["detail"]
    assert len(calls) == 2  # retried once


def test_release_art_is_passed_through_for_the_matches_page(
    client: TestClient, lib: Library
) -> None:
    def archive(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/release/{GOOD}/front-250":
            return httpx.Response(200, content=cover_png())
        return httpx.Response(404)

    client.app.dependency_overrides[coverart_dep] = lambda: CoverArtClient(  # type: ignore[attr-defined]
        "Overture-test/0.1 (me@example.org)", transport=httpx.MockTransport(archive)
    )
    ok = client.get("/api/enrich/release-art", params={"release_id": GOOD})
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert "max-age" in ok.headers["cache-control"]
    assert client.get("/api/enrich/release-art", params={"release_id": BIG}).status_code == 404
    assert client.get("/api/enrich/release-art", params={"release_id": "x"}).status_code == 422


def test_accepting_suggestions_can_take_the_cover_art_too(client: TestClient, lib: Library) -> None:
    def archive(request: httpx.Request) -> httpx.Response:
        if request.url.path == f"/release/{GOOD}/front-1200":
            return httpx.Response(200, content=cover_png())
        return httpx.Response(404)

    client.app.dependency_overrides[coverart_dep] = lambda: CoverArtClient(  # type: ignore[attr-defined]
        "Overture-test/0.1 (me@example.org)", transport=httpx.MockTransport(archive)
    )
    bulk.suggest_albums(get_engine(), make_client())
    (s,) = client.get("/api/enrich/suggestions").json()["items"]
    r = client.post("/api/enrich/suggestions/accept", json={"ids": [s["id"]], "cover": True})
    assert r.status_code == 201, r.text
    assert r.json()["covers"] == 1
    wait_job(client, client.post(f"/api/changesets/{r.json()['changeset']['id']}/apply"))
    assert read_tags(lib.root / "Radiohead/OK/02.flac").cover is not None


# ---- other sources: Discogs, extra cover art, AcoustID ---------------------------------------


def discogs_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    assert request.headers["authorization"] == "Discogs token=TOKEN"
    if path == "/database/search":
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": 4242,
                        "title": "Radiohead (2) - OK Computer",
                        "year": "1997",
                        "country": "UK",
                    },
                    {"id": 77, "title": "Radiohead - OK Computer (Live)", "year": "2001"},
                ]
            },
        )
    if path == "/releases/77":
        return httpx.Response(
            200,
            json={
                "id": 77,
                "title": "OK Computer (Live)",
                "year": 2001,
                "artists": [{"name": "Radiohead"}],
                "tracklist": [{"position": "1", "type_": "track", "title": "Other"}],
            },
        )
    if path == "/releases/4242":
        return httpx.Response(
            200,
            json={
                "id": 4242,
                "title": "OK Computer",
                "year": 1997,
                "released": "1997-06-00",
                "country": "UK",
                "artists": [{"name": "Radiohead (2)"}],
                "genres": ["Electronic", "Rock"],
                "styles": ["Alternative Rock"],
                "labels": [{"name": "Parlophone", "catno": "NODATA 02"}],
                "tracklist": [
                    {"position": "", "type_": "heading", "title": "Side one"},
                    *[
                        {"position": str(i + 1), "type_": "track", "title": t}
                        for i, t in enumerate(TITLES)
                    ],
                ],
            },
        )
    return httpx.Response(404)


@pytest.fixture
def discogs(client: TestClient, lib: Library) -> Iterator[None]:
    from overture.api.deps import discogs_dep
    from overture.providers.discogs import DiscogsClient

    client.app.dependency_overrides[discogs_dep] = lambda: DiscogsClient(  # type: ignore[attr-defined]
        "Overture-test/0.1 (me@example.org)",
        "TOKEN",
        base_url="https://discogs.test",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(discogs_handler),
    )
    yield


def test_discogs_releases_are_matched_previewed_and_staged_like_musicbrainz_ones(
    client: TestClient, lib: Library, discogs: None
) -> None:
    key = album_key(client)
    found = client.get(
        "/api/enrich/candidates", params={"album_key": key, "source": "discogs"}
    ).json()
    assert isinstance(found, list), found
    assert [c["id"] for c in found][0] == "4242"
    assert found[0]["checked"] and (found[0]["matched"], found[0]["total"]) == (3, 3)
    assert found[0]["track_count"] == 3  # Discogs search results carry none; taken from the release
    assert found[0]["artists"] == ["Radiohead"]  # "(2)" is Discogs' way to tell artists apart

    params = {
        "album_key": key,
        "release_id": "4242",
        "source": "discogs",
        "fields": "ids,album,date,genres",
    }
    preview = client.get("/api/enrich/preview", params=params).json()
    changed = {c["field"] for t in preview["tracks"] for c in t["changes"]}
    assert "genres" in changed and "date" in changed
    assert "musicbrainz_albumid" not in changed  # a Discogs number is not a MusicBrainz id

    staged = client.post(
        "/api/enrich/stage",
        params={"source": "discogs"},
        json={"album_key": key, "release_id": "4242", "fields": ["ids", "album", "date", "genres"]},
    )
    assert staged.status_code == 201
    cs = staged.json()["changeset"]
    assert cs["label"] == "Discogs: OK Computer"
    items = client.get(f"/api/changesets/{cs['id']}/items").json()["items"]
    patch = items[0]["patch"]
    assert patch["genres"] == ["Electronic", "Rock", "Alternative Rock"]
    assert patch["date"] == "1997-06" and "musicbrainz_albumid" not in patch


def test_discogs_needs_a_token_and_parses_vinyl_positions(client: TestClient, lib: Library) -> None:
    from overture.providers.discogs import parse_tracklist

    key = album_key(client)
    r = client.get("/api/enrich/candidates", params={"album_key": key, "source": "discogs"})
    assert r.status_code == 409 and "token" in r.json()["detail"]
    assert (
        client.get("/api/enrich/candidates", params={"album_key": key, "source": "x"}).status_code
        == 422
    )

    tracks, totals = parse_tracklist(
        [
            {"position": "A1", "type_": "track", "title": "One"},
            {"position": "A2", "type_": "track", "title": "Two"},
            {"position": "B1", "type_": "track", "title": "Three"},
            {"position": "2-1", "type_": "track", "title": "Disc two"},
            {"position": "", "type_": "heading", "title": "ignored"},
        ]
    )
    assert [(t.disc, t.number) for t in tracks] == [(1, 1), (1, 2), (1, 3), (2, 1)]
    assert totals == {1: 3, 2: 1}


PNG_URL = "https://is1-ssl.mzstatic.com/image/thumb/Music/100x100bb.jpg"


def cover_transport(request: httpx.Request) -> httpx.Response:
    from tests.integration.test_artwork_api import png

    url = str(request.url)
    if request.url.host == "itunes.apple.com":
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "collectionName": "OK Computer",
                        "artistName": "Radiohead",
                        "artworkUrl100": PNG_URL,
                    },
                    {
                        "collectionName": "Unrelated",
                        "artistName": "Someone",
                        "artworkUrl100": PNG_URL,
                    },
                ]
            },
        )
    if request.url.host == "api.deezer.com":
        return httpx.Response(500)  # one source failing must not hide the others
    if request.url.host == "webservice.fanart.tv":
        return httpx.Response(404)
    if "mzstatic.com" in url:
        assert "1200x1200bb" in url
        return httpx.Response(200, content=png())
    return httpx.Response(404)


def test_cover_picker_collects_covers_from_every_source_and_skips_failures(
    client: TestClient, lib: Library
) -> None:
    from overture.api.deps import cover_finder_dep
    from overture.providers.covers import CoverFinder, allowed

    client.app.dependency_overrides[cover_finder_dep] = lambda: CoverFinder(  # type: ignore[attr-defined]
        "UA (me@example.org)", transport=httpx.MockTransport(cover_transport)
    )
    # the archive has the release's front cover too
    client.app.dependency_overrides[coverart_dep] = lambda: CoverArtClient(  # type: ignore[attr-defined]
        "UA (me@example.org)", transport=httpx.MockTransport(lambda r: httpx.Response(404))
    )
    r = client.get(
        "/api/enrich/covers",
        params={"artist": "Radiohead", "album": "OK Computer", "release_id": GOOD},
    )
    assert r.status_code == 200
    (cover,) = (
        r.json()
    )  # Apple Music only: the archive has none, Deezer errored, the other hit is unrelated
    assert cover["source"] == "Apple Music" and cover["width"] > 0
    assert client.get(f"/api/artwork/{cover['sha']}").status_code == 200  # stored, ready to use
    assert (
        client.get("/api/enrich/covers", params={"album": "x", "release_id": "nope"}).status_code
        == 422
    )

    # only the services' own image hosts can be fetched
    assert allowed(PNG_URL) and allowed("https://assets.fanart.tv/x.jpg")
    assert not allowed("http://is1-ssl.mzstatic.com/x.jpg") and not allowed(
        "https://evil.example/mzstatic.com"
    )
    assert not allowed("https://mzstatic.com.evil.example/x.jpg")


def test_fanart_covers_are_filed_under_the_release_group(client: TestClient, lib: Library) -> None:
    from overture.providers.covers import CoverFinder

    seen: list[str] = []

    def fanart(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "webservice.fanart.tv":
            return httpx.Response(
                200,
                json={
                    "albums": {
                        "rg-1": {
                            "albumcover": [{"url": "https://assets.fanart.tv/a.jpg", "likes": "3"}]
                        }
                    }
                },
            )
        return httpx.Response(404)

    finder = CoverFinder(
        "UA", itunes=False, deezer=False, fanart_key="K", transport=httpx.MockTransport(fanart)
    )
    found = finder.find("Radiohead", "OK Computer", release_group_id="rg-1")
    assert [(c.source, c.url) for c in found] == [("Fanart.tv", "https://assets.fanart.tv/a.jpg")]
    assert "api_key=K" in seen[0] and "/albums/rg-1" in seen[0]
    assert CoverFinder("UA", itunes=False, deezer=False, fanart_key="K").find("a", "b") == []


def test_acoustid_identifies_songs_and_reports_what_is_missing(
    client: TestClient, lib: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    from overture.api.deps import acoustid_dep
    from overture.providers import acoustid as acoustid_module
    from overture.providers.acoustid import AcoustIdClient

    status = client.get("/api/enrich/status").json()["sources"]
    assert status["acoustid"] is False and status["discogs"] is False
    assert client.post("/api/enrich/identify", json={"track_ids": [1]}).status_code == 409

    def lookup(request: httpx.Request) -> httpx.Response:
        assert b"fingerprint=FP" in request.content
        return httpx.Response(
            200,
            json={
                "status": "ok",
                "results": [
                    {
                        "score": 0.97,
                        "recordings": [
                            {
                                "id": "99999999-9999-4999-8999-999999999999",
                                "title": "Airbag",
                                "artists": [{"name": "Radiohead"}],
                                "releasegroups": [
                                    {
                                        "releases": [
                                            {
                                                "id": GOOD,
                                                "title": "OK Computer",
                                                "date": {"year": 1997, "month": 6},
                                                "country": "GB",
                                            }
                                        ]
                                    }
                                ],
                            }
                        ],
                    },
                    {"score": 0.2, "recordings": [{"id": "x", "title": "noise"}]},
                ],
            },
        )

    client.app.dependency_overrides[acoustid_dep] = lambda: AcoustIdClient(  # type: ignore[attr-defined]
        "KEY", "UA", limiter=RateLimiter(0), transport=httpx.MockTransport(lookup)
    )
    monkeypatch.setattr(
        "overture.api.routes.enrich.fingerprint",
        lambda path: (
            (200, "FP")
            if "01" in path.name
            else (_ for _ in ()).throw(
                acoustid_module.ProviderError("fpcalc could not read " + path.name)
            )
        ),
    )
    ids = [t["id"] for t in client.get("/api/tracks").json()["items"]][:2]
    out = client.post("/api/enrich/identify", json={"track_ids": ids + [9999]}).json()
    assert len(out) == 2  # the unknown id is skipped
    ok = next(o for o in out if o["matches"])
    (match,) = ok["matches"]  # the 0.2 result is below the confidence floor
    assert match["recording_id"].startswith("99999999") and match["score"] == 0.97
    assert match["releases"][0]["date"] == "1997-06"
    bad = next(o for o in out if not o["matches"])
    assert "could not read" in bad["error"]
    assert client.post("/api/enrich/identify", json={"track_ids": []}).status_code == 422


def test_acoustid_errors_that_would_repeat_stop_the_batch() -> None:
    from overture.providers.acoustid import AcoustIdClient
    from overture.providers.base import ProviderError

    client = AcoustIdClient(
        "BAD",
        "UA",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(lambda r: httpx.Response(400)),
    )
    with pytest.raises(ProviderError, match="key"):
        client.lookup(100, "FP")
    boom = AcoustIdClient(
        "K",
        "UA",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(
            lambda r: httpx.Response(
                200, json={"status": "error", "error": {"message": "bad fingerprint"}}
            )
        ),
    )
    with pytest.raises(ProviderError, match="bad fingerprint"):
        boom.lookup(100, "FP")


def test_library_state_counts_partial_albums_and_completes_their_ids(
    client: TestClient, lib: Library
) -> None:
    # tag one of the three tracks with the release id: the album is now "partial"
    from overture.domain.models import TagPatch
    from overture.tagio.registry import write_tags

    first = lib.root / "Radiohead/OK/01.flac"
    write_tags(first, TagPatch(path=first, set={"musicbrainz_albumid": GOOD}))
    scan(get_engine(), [lib.root])
    state = client.get("/api/enrich/state").json()
    assert (state["matched"], state["partial"], state["completable"]) == (0, 1, 1)
    assert state["to_look_up"] == 0  # a known release needs no search

    done = client.post("/api/enrich/complete")
    assert done.status_code == 201, done.text
    assert done.json()["albums"] == 1 and done.json()["tracks"] == 3
    cs = done.json()["changeset"]
    ids = {
        i["patch"].get("musicbrainz_albumid")
        for i in client.get(f"/api/changesets/{cs['id']}/items").json()["items"]
    }
    assert ids - {None} == {GOOD}  # the track that had it already needs no change
    wait_job(client, client.post(f"/api/changesets/{cs['id']}/apply"))
    scan(get_engine(), [lib.root])
    state = client.get("/api/enrich/state").json()
    assert (state["matched"], state["partial"]) == (1, 0)
    assert client.post("/api/enrich/complete").status_code == 409  # nothing left to complete
