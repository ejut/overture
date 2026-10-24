from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from overture.config import get_settings
from overture.db.engine import get_engine
from overture.library.scanner import scan
from tests.conftest import Library, wait_job


def test_health(client: TestClient) -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


NAMES = ["Alpha", "Bravo", "Charlie", "Delta", "Echo"]


def test_browse_and_search(client: TestClient, tmp_path: Path) -> None:
    lib = Library(tmp_path / "music")
    for i in range(5):
        lib.add(f"A/{i}.flac", title=NAMES[i], artists=["Band"], album="LP", track_number=i + 1)
    scan(get_engine(), [lib.root])

    page = client.get("/api/tracks", params={"limit": 3}).json()
    assert len(page["items"]) == 3 and page["next_cursor"]
    assert page["items"][0]["tags"]["artists"] == ["Band"]
    rest = client.get("/api/tracks", params={"limit": 3, "cursor": page["next_cursor"]}).json()
    assert len(rest["items"]) == 2 and rest["next_cursor"] is None

    albums = client.get("/api/albums").json()["items"]
    assert [(a["album"], a["track_count"]) for a in albums] == [("LP", 5)]

    artists = client.get("/api/artists").json()["items"]
    assert [(a["album_count"], a["track_count"]) for a in artists] == [(1, 5)]
    key = artists[0]["artist_key"]
    assert len(client.get("/api/albums", params={"artist_key": key}).json()["items"]) == 1

    # words only: the temp path is indexed too and contains digits that would match "3"
    hits = client.get("/api/search", params={"q": "charl"}).json()["items"]
    assert [h["title"] for h in hits] == ["Charlie"]
    assert client.get("/api/tracks", params={"limit": 9999}).status_code == 422


def test_changeset_roundtrip(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = Library(tmp_path / "music")
    f = lib.add("A/1.flac", title="One", artists=["Band"], album="LP")
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    scan(get_engine(), [lib.root])

    bad = client.post("/api/changesets", json={"patches": [{"path": str(f), "set": {"nope": 1}}]})
    assert bad.status_code == 422 and "unknown field" in bad.json()["detail"][0]["error"]

    r = client.post(
        "/api/changesets",
        json={"label": "fix", "patches": [{"path": str(f), "set": {"title": "Uno"}}]},
    )
    assert r.status_code == 201
    cs_id = r.json()["id"]
    assert r.json()["counts"] == {"pending": 1}

    items = client.get(f"/api/changesets/{cs_id}/items").json()
    assert items["items"][0]["patch"] == {"title": "Uno"} and items["next_after"] is None

    job = wait_job(client, client.post(f"/api/changesets/{cs_id}/apply"))
    assert job["result"] == {"done": 1, "conflicts": 0, "failed": 0, "status": "applied"}
    assert client.get("/api/search", params={"q": "uno"}).json()["items"][0]["title"] == "Uno"
    assert client.post(f"/api/changesets/{cs_id}/apply").status_code == 409

    wait_job(client, client.post(f"/api/changesets/{cs_id}/undo"))
    assert client.get(f"/api/changesets/{cs_id}").json()["status"] == "undone"
    listed = client.get("/api/changesets").json()[0]
    assert listed["status"] == "undone" and listed["counts"] == {"undone": 1}
    assert client.get("/api/changesets/999").status_code == 404
    assert client.get("/api/changesets/counts").json() == {"undone": 1}
    assert len(client.get("/api/changesets", params={"status": ["undone", "applied"]}).json()) == 1
    assert client.get("/api/changesets", params={"status": "staged"}).json() == []

    monkeypatch.setenv("OVERTURE_READ_ONLY", "true")
    get_settings.cache_clear()
    again = client.post(
        "/api/changesets", json={"patches": [{"path": str(f), "set": {"title": "X"}}]}
    ).json()["id"]
    assert client.post(f"/api/changesets/{again}/apply").status_code == 403


def test_scan_job_with_progress_stream(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = Library(tmp_path / "music")
    for i in range(3):
        lib.add(f"A/{i}.flac", title=f"S{i}")
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()

    first = client.post("/api/jobs/scan")
    job = wait_job(client, first)
    assert job["result"]["added"] == 3 and job["progress"] == job["total"] == 3
    assert len(client.get("/api/tracks").json()["items"]) == 3

    with client.stream("GET", f"/api/jobs/{job['id']}/events") as stream:
        body = "".join(stream.iter_text())
    assert body.startswith("event: job\ndata: ") and '"status": "succeeded"' in body

    assert client.get("/api/jobs", params={"active": True}).json() == []
    assert client.get("/api/jobs/999").status_code == 404
    assert client.get("/api/jobs/999/events").status_code == 404


def test_system_status_reports_roots_scans_and_hides_secrets(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = Library(tmp_path / "music")
    for i in range(2):
        lib.add(f"A/{i}.flac", title=f"S{i}")
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    monkeypatch.setenv("OVERTURE_NAVIDROME_URL", "http://nd.example")
    monkeypatch.setenv("OVERTURE_NAVIDROME_USER", "u")
    monkeypatch.setenv("OVERTURE_NAVIDROME_PASSWORD", "hunter2-secret")
    get_settings.cache_clear()

    before = client.get("/api/system").json()
    assert before["last_scan"] is None and before["tracks"] == 0

    wait_job(client, client.post("/api/jobs/scan"))
    wait_job(client, client.post("/api/jobs/scan", params={"full": True}))
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", f"{lib.root},{tmp_path / 'missing'}")
    get_settings.cache_clear()
    r = client.get("/api/system")
    status = r.json()
    assert "hunter2-secret" not in r.text
    assert [(x["exists"], x["tracks"]) for x in status["roots"]] == [(True, 2), (False, 0)]
    assert status["tracks"] == 2 and status["schema_revision"]
    assert (
        status["last_scan"]["full"] is True
        and status["last_full_scan"]["job_id"] == status["last_scan"]["job_id"]
    )
    assert status["navidrome_configured"] is True and status["musicbrainz_configured"] is False
    assert status["database_bytes"] > 0


def test_album_page_data(client: TestClient, tmp_path: Path) -> None:
    from overture.db.repositories import audit as audit_repo

    lib = Library(tmp_path / "music")
    for i in range(3):
        lib.add(
            f"Band/LP/{i}.flac",
            title=f"S{i}",
            artists=["Band"],
            album="LP",
            date="1999-05-01",
            genres=["Rock"],
            track_number=i + 1,
        )
    lib.add("Band/Other/x.flac", title="X", artists=["Band"], album="Other")
    engine = get_engine()
    scan(engine, [lib.root])
    album = next(a for a in client.get("/api/albums").json()["items"] if a["album"] == "LP")
    ids = [
        t["id"]
        for t in client.get("/api/tracks", params={"album_key": album["album_key"]}).json()["items"]
    ]
    with engine.begin() as conn:
        audit_repo.replace_findings(
            conn,
            [
                {
                    "check_name": "c",
                    "severity": "warning",
                    "message": "mine",
                    "fingerprint": "a",
                    "track_ids": [ids[1]],
                },
                {
                    "check_name": "c",
                    "severity": "warning",
                    "message": "elsewhere",
                    "fingerprint": "b",
                    "track_ids": [999],
                },
            ],
        )

    detail = client.get("/api/album", params={"album_key": album["album_key"]}).json()
    assert (detail["album"], detail["album_artist"], detail["track_count"]) == ("LP", "Band", 3)
    assert (
        detail["years"] == ["1999"]
        and detail["genres"] == ["Rock"]
        and detail["formats"] == {"flac": 3}
    )
    assert (
        detail["total_length_s"] > 0
        and detail["tracks_without_release_id"] == 3
        and detail["release_ids"] == []
    )
    assert [f["message"] for f in detail["findings"]] == ["mine"]
    assert client.get("/api/album", params={"album_key": "nope"}).status_code == 404

    listed = client.get("/api/audit/findings", params={"check": "c"}).json()["items"]
    mine = next(f for f in listed if f["message"] == "mine")
    assert [(x["album"], x["album_artist"], x["track_count"]) for x in mine["albums"]] == [
        ("LP", "Band", 1)
    ]
    assert mine["album_total"] == 1 and mine["files"] == ["1.flac"]
    elsewhere = next(f for f in listed if f["message"] == "elsewhere")
    assert elsewhere["albums"] == [] and elsewhere["album_total"] == 0


def test_navidrome_endpoints(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    status = client.get("/api/integrations/navidrome").json()
    assert status == {"configured": False, "rescan_pending": False, "last_rescan": None}
    assert client.post("/api/integrations/navidrome/rescan").status_code == 409
    assert client.post("/api/integrations/navidrome/test").status_code == 409

    monkeypatch.setenv("OVERTURE_NAVIDROME_URL", "http://127.0.0.1:1")  # nothing listens
    monkeypatch.setenv("OVERTURE_NAVIDROME_USER", "u")
    monkeypatch.setenv("OVERTURE_NAVIDROME_PASSWORD", "p")
    get_settings.cache_clear()
    assert client.get("/api/integrations/navidrome").json()["configured"] is True
    assert client.post("/api/integrations/navidrome/test").status_code == 502
    r = client.post("/api/integrations/navidrome/rescan")
    assert r.status_code == 502 and "t=" not in r.json()["detail"]
    assert client.get("/api/integrations/navidrome").json()["last_rescan"]["ok"] is False


def test_web_ui_is_served_without_shadowing_the_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<title>Overture</title>")
    monkeypatch.setenv("OVERTURE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("OVERTURE_WEB_DIR", str(web))
    get_settings.cache_clear()
    get_engine.cache_clear()
    from overture.main import create_app

    try:
        with TestClient(create_app()) as c:
            assert "Overture" in c.get("/").text
            assert c.get("/api/health").json()["status"] == "ok"
            assert c.get("/api/nope").status_code == 404
    finally:
        get_engine().dispose()
        get_settings.cache_clear()
        get_engine.cache_clear()


def test_repo_web_ui_references_existing_files() -> None:
    import re

    web = Path(__file__).parents[2] / "web"
    index = (web / "index.html").read_text()
    for ref in re.findall(r'(?:href|src)="([^"]+)"', index):
        if ref.startswith("data:"):
            continue
        assert (web / ref).is_file(), ref
    for module in (web / "js").glob("*.js"):
        for imp in re.findall(r'from "\./([^"]+)"', module.read_text()):
            assert (web / "js" / imp).is_file(), f"{module.name} imports {imp}"


def test_audit_endpoints(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = Library(tmp_path / "music")
    padded = lib.add(
        "a.flac",
        title="Padded",
        artists=["A"],
        album="LP",
        track_number=1,
        date="2000",
        genres=["g"],
    )
    from mutagen.flac import FLAC

    raw = FLAC(padded)
    raw["title"] = "Pad  ded"  # the tag writer would refuse this, so write the raw comment
    raw.save()
    lib.add("bare.flac")
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    scan(get_engine(), [lib.root])

    assert client.get("/api/audit/summary").json()["last_run"] is None
    wait_job(client, client.post("/api/audit/run"))
    summary = client.get("/api/audit/summary").json()
    by_name = {c["name"]: c for c in summary["checks"]}
    assert by_name["missing_title"]["total"] == 1 and by_name["whitespace"]["fixable"] is True
    assert summary["last_run"] is not None

    page = client.get("/api/audit/findings", params={"check": "whitespace"}).json()
    (finding,) = page["items"]
    assert finding["fixable"] and page["next_after"] is None
    tracks = client.get(
        "/api/tracks", params={"ids": ",".join(map(str, finding["track_ids"]))}
    ).json()
    assert [t["path"] for t in tracks["items"]] == [str(lib.root.resolve() / "a.flac")]

    cs = client.post(f"/api/audit/findings/{finding['id']}/stage")
    assert cs.status_code == 201 and cs.json()["counts"] == {"pending": 1}
    nofix = client.get("/api/audit/findings", params={"check": "missing_title"}).json()["items"][0]
    assert client.post(f"/api/audit/findings/{nofix['id']}/stage").status_code == 409
    assert client.post("/api/audit/stage", json={"check": "whitespace"}).status_code == 201

    assert client.post(f"/api/audit/findings/{nofix['id']}/dismiss").status_code == 204
    assert client.get("/api/audit/summary").json()["dismissed"] == 1
    assert (
        client.get("/api/audit/findings", params={"check": "missing_title"}).json()["items"] == []
    )
    assert (
        len(
            client.get(
                "/api/audit/findings", params={"check": "missing_title", "dismissed": True}
            ).json()["items"]
        )
        == 1
    )
    assert client.post(f"/api/audit/findings/{nofix['id']}/restore").status_code == 204
    assert client.post("/api/audit/findings/9999/dismiss").status_code == 404


def test_track_sorting_and_cursor_errors(client: TestClient, tmp_path: Path) -> None:
    lib = Library(tmp_path / "music")
    for i, title in enumerate(["b", "A", "c"]):
        lib.add(f"{i}.flac", title=title, artists=["X"], album="L", track_number=i + 1)
    scan(get_engine(), [lib.root])

    def titles(**params: object) -> list[str]:
        page = client.get("/api/tracks", params={"limit": 2, **params}).json()
        out = [t["title"] for t in page["items"]]
        if page["next_cursor"]:
            more = client.get(
                "/api/tracks", params={"limit": 2, "cursor": page["next_cursor"], **params}
            )
            out += [t["title"] for t in more.json()["items"]]
        return out

    assert titles(sort="title") == ["A", "b", "c"]
    assert titles(sort="title", dir="desc") == ["c", "b", "A"]
    assert client.get("/api/tracks", params={"sort": "nope"}).status_code == 422
    assert client.get("/api/tracks", params={"dir": "sideways"}).status_code == 422
    bad = client.get("/api/tracks", params={"sort": "title", "cursor": "garbage"})
    assert bad.status_code == 422


def test_batch_operations_stage_changesets(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from overture.tagio.registry import read_tags

    lib = Library(tmp_path / "music")
    paths = [
        lib.add(
            f"A/0{i} - Band - Song {i}.flac", title=f"live: song {i}", artists=["Band"], album="LP"
        )
        for i in (1, 2, 3)
    ]
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    scan(get_engine(), [lib.root])
    ids = [t["id"] for t in client.get("/api/tracks").json()["items"]]

    assert "find_replace" in client.get("/api/ops").json()
    r = client.post(
        "/api/ops/find_replace", json={"ids": ids, "params": {"field": "title", "find": "live: "}}
    )
    assert r.status_code == 201, r.text
    cs = r.json()["changeset"]["id"]
    assert r.json()["patches"] == 3
    wait_job(client, client.post(f"/api/changesets/{cs}/apply"))
    assert read_tags(paths[0]).title == "song 1"

    again = client.post(
        "/api/ops/find_replace", json={"ids": ids, "params": {"field": "title", "find": "live: "}}
    )
    assert again.status_code == 409  # nothing left to change

    pattern = {"pattern": "{track} - {artist} - Song {title}"}
    r = client.post("/api/ops/from_filename", json={"ids": ids, "params": pattern})
    assert r.status_code == 201 and r.json()["patches"] == 3

    assert client.post("/api/ops/nope", json={"ids": ids}).status_code == 422
    assert client.post("/api/ops/renumber", json={"ids": []}).status_code == 422
    assert (
        client.post("/api/ops/renumber", json={"ids": ids, "params": {"bogus": 1}}).status_code
        == 422
    )
    assert (
        client.post(
            "/api/ops/find_replace",
            json={"ids": ids, "params": {"field": "title", "find": "(", "regex": True}},
        ).status_code
        == 422
    )


def test_rename_operation_over_the_api(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = Library(tmp_path / "music")
    lib.add("x/old.flac", title="Nice Title", artists=["A"], album="LP", track_number=7)
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    scan(get_engine(), [lib.root])
    ids = [client.get("/api/tracks").json()["items"][0]["id"]]

    bad = client.post(
        "/api/ops/rename_from_tags", json={"ids": ids, "params": {"template": "{nope|title}"}}
    )
    assert bad.status_code == 422
    escape = client.post(
        "/api/ops/rename_from_tags",
        json={"ids": ids, "params": {"template": "../{title}", "move": True}},
    )
    assert escape.status_code == 422
    r = client.post(
        "/api/ops/rename_from_tags", json={"ids": ids, "params": {"template": "{track:02} {title}"}}
    )
    assert r.status_code == 201, r.text
    cs = r.json()["changeset"]["id"]
    item = client.get(f"/api/changesets/{cs}/items").json()["items"][0]
    assert item["patch"]["path"].endswith("x/07 Nice Title.flac") and item["before"][
        "path"
    ].endswith("x/old.flac")
    wait_job(client, client.post(f"/api/changesets/{cs}/apply"))
    assert (lib.root / "x/07 Nice Title.flac").is_file() and not (lib.root / "x/old.flac").exists()
    track = client.get("/api/tracks").json()["items"][0]
    assert track["path"].endswith("07 Nice Title.flac") and track["id"] == ids[0]
    wait_job(client, client.post(f"/api/changesets/{cs}/undo"))
    assert (lib.root / "x/old.flac").is_file()


def test_stats(client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lib = Library(tmp_path / "music")
    lib.add(
        "a.flac", title="A", artists=["X"], album="LP", genres=["Rock", "Pop"], date="1994-05-01"
    )
    lib.add("b.mp3", title="B", artists=["X"], album="LP", genres=["Rock"], date="2003")
    lib.add("c.m4a")
    scan(get_engine(), [lib.root])
    from overture.library.stats import library_stats

    s = library_stats(get_engine(), use_cache=False)
    assert (s["tracks"], s["albums"]) == (3, 2) and s["bytes"] > 0
    assert {f["format"]: f["tracks"] for f in s["formats"]} == {"flac": 1, "mp3": 1, "m4a": 1}
    assert s["missing"]["title"] == 1 and s["missing"]["genres"] == 1 and s["missing"]["cover"] == 3
    assert s["decades"] == [{"decade": "1990s", "tracks": 1}, {"decade": "2000s", "tracks": 1}]
    assert s["genres"][0] == {"genre": "Rock", "tracks": 2}
    assert client.get("/api/stats").json()["tracks"] == 3


def test_folders_and_recursive_track_listing(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = Library(tmp_path / "music")
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    lib.add("Band/LP/1.flac", title="One")
    lib.add("Band/LP/2.flac", title="Two")
    lib.add("Band/Live/3.flac", title="Three")
    lib.add("Band 2/LP/4.flac", title="Four")  # a sibling whose name merely starts the same
    lib.add("100%/x/5.flac", title="Five")  # LIKE wildcards in names are literal
    scan(get_engine(), [lib.root])
    assert client.get("/api/roots").json() == [str(lib.root)]
    body = client.get("/api/folders").json()
    counts = {f["path"].removeprefix(str(lib.root)): f["tracks"] for f in body["folders"]}
    assert counts == {"/Band/LP": 2, "/Band/Live": 1, "/Band 2/LP": 1, "/100%/x": 1}

    def titles(**params: object) -> list[str]:
        items = client.get("/api/tracks", params=params).json()["items"]
        return sorted(t["title"] for t in items)

    band = str(lib.root / "Band")
    assert titles(folder=band) == []
    assert titles(folder=band, recursive=True) == ["One", "Three", "Two"]
    assert titles(folder=str(lib.root / "Band" / "LP")) == ["One", "Two"]
    assert titles(folder=str(lib.root / "100%"), recursive=True) == ["Five"]
    assert titles(folder=str(lib.root / "%"), recursive=True) == []


def test_list_filters_missing_tags_and_audit_findings(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = Library(tmp_path / "music")
    whole = dict(artists=["A"], album="LP", track_number=1, date="2000", genres=["g"])
    lib.add("a/ok.flac", title="Whole", **whole)
    lib.add("a/nogenre.flac", title="No genre", **{**whole, "genres": []})
    lib.add("b/bare.flac")
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    scan(get_engine(), [lib.root])

    def titles(path: str = "/api/tracks", **params: object) -> list[str]:
        items = client.get(path, params=params).json()["items"]
        return sorted(t["title"] for t in items)

    assert titles(missing="genre") == ["", "No genre"]
    assert titles(missing="genre,date") == ["", "No genre"]  # any of the listed fields
    assert titles(missing="title") == [""]
    assert client.get("/api/tracks", params={"missing": "nonsense"}).status_code == 422

    # the same conditions narrow albums, artists and search results
    albums = client.get("/api/albums", params={"missing": "genre"}).json()["items"]
    assert sum(a["track_count"] for a in albums) == 2
    artists = client.get("/api/artists", params={"missing": "title"}).json()["items"]
    assert sum(a["track_count"] for a in artists) == 1
    assert titles("/api/search", q="whole", missing="genre") == []
    assert titles("/api/search", q="genre", missing="genre") == ["No genre"]

    wait_job(client, client.post("/api/audit/run"))
    choices = client.get("/api/filters").json()
    assert [c["id"] for c in choices["missing"]][:3] == ["title", "artist", "album"]
    audit = {c["id"]: c for c in choices["audit"]}
    assert "missing_title" not in audit and audit["whitespace"]["open"] == 0
    assert titles(audit="missing_genre") == ["", "No genre"]
    assert titles(audit="missing_genre", missing="title") == [""]  # filters narrow each other
    assert titles(audit="whitespace") == []

    # the directory tree only counts matching tracks
    counts = {
        f["path"].removeprefix(str(lib.root)): f["tracks"]
        for f in client.get("/api/folders", params={"missing": "title"}).json()["folders"]
    }
    assert counts == {"/b": 1}


def test_values_lists_used_tag_values_for_the_edit_panel(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = Library(tmp_path / "music")
    lib.add(
        "a/1.flac", title="A", artists=["Radiohead", "Thom"], album="OK Computer", genres=["Rock"]
    )
    lib.add(
        "a/2.flac",
        title="B",
        artists=["Radiohead"],
        album="OK Computer",
        genres=["Rock", "Art Rock"],
    )
    lib.add("b/3.flac", title="C", artists=["The Beatles"], album="Help!", genres=["Pop"])
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    scan(get_engine(), [lib.root])

    def values(field: str, q: str = "") -> list[tuple[object, object]]:
        r = client.get("/api/values", params={"field": field, "q": q})
        assert r.status_code == 200
        return [(v["value"], v["tracks"]) for v in r.json()]

    assert values("artists", "rad") == [("Radiohead", 2)]
    assert values("artists", "BEAT") == [("The Beatles", 1)]  # inside the word, any case
    assert values("genres", "rock") == [("Rock", 2), ("Art Rock", 1)]  # starts-with first
    assert values("album", "ok") == [("OK Computer", 2)]
    assert values("artists")[0] == ("Radiohead", 2)  # nothing typed: most used first
    assert values("genres", "100%") == []  # LIKE wildcards are literal
    assert client.get("/api/values", params={"field": "title"}).status_code == 422


def test_suggest_finds_artists_albums_and_songs_despite_typos(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = Library(tmp_path / "music")
    lib.add("a/1.flac", title="Karma Police", artists=["Radiohead"], album="OK Computer")
    lib.add("a/2.flac", title="Airbag", artists=["Radiohead"], album="OK Computer")
    lib.add("b/3.flac", title="Yesterday", artists=["The Beatles"], album="Help!")
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    scan(get_engine(), [lib.root])

    def suggest(q: str) -> dict[str, list[dict[str, object]]]:
        return client.get("/api/suggest", params={"q": q}).json()

    found = suggest("radiohed")  # a typo
    assert [a["name"] for a in found["artists"]] == ["Radiohead"]
    assert found["artists"][0]["tracks"] == 2
    assert [a["album"] for a in found["albums"]] == ["OK Computer"]
    assert sorted(s["title"] for s in found["songs"]) == ["Airbag", "Karma Police"]
    assert [a["name"] for a in suggest("beatels")["artists"]] == ["The Beatles"]
    assert [s["title"] for s in suggest("karm pol")["songs"]] == ["Karma Police"]
    assert [a["album"] for a in suggest("ok compu")["albums"]] == ["OK Computer"]
    assert suggest("zzzzzz") == {"artists": [], "albums": [], "songs": []}
    assert suggest("") == {"artists": [], "albums": [], "songs": []}


def test_find_text_narrows_the_browsing_lists(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = Library(tmp_path / "music")
    lib.add("a/1.flac", title="Karma Police", artists=["Radiohead"], album="OK Computer")
    lib.add("a/2.flac", title="Airbag", artists=["Radiohead"], album="OK Computer")
    lib.add("b/3.flac", title="Yesterday", artists=["The Beatles"], album="Help!", genres=["Pop"])
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    scan(get_engine(), [lib.root])

    def get(path: str, **params: object) -> dict[str, list[dict[str, object]]]:
        return client.get(path, params=params).json()

    assert [t["title"] for t in get("/api/tracks", find="karm", sort="title")["items"]] == [
        "Karma Police"
    ]
    assert len(get("/api/tracks", find="radiohead")["items"]) == 2
    assert len(get("/api/tracks", find="genre:pop")["items"]) == 1  # the search language works
    assert [a["artist"] for a in get("/api/artists", find="beat")["items"]] == ["The Beatles"]
    assert [a["album"] for a in get("/api/albums", find="radio")["items"]] == ["OK Computer"]
    folders = get("/api/folders", find="yester")["folders"]
    assert [f["path"].removeprefix(str(lib.root)) for f in folders] == ["/b"]
    assert get("/api/tracks", find="  ")["items"].__len__() == 3  # nothing to match: no filter
    assert client.get("/api/tracks", params={"find": "year:abc"}).status_code == 422


def test_ui_files_are_revalidated_so_updates_show_up(client: TestClient, tmp_path: Path) -> None:
    r = client.get("/api/health")
    assert r.headers["cache-control"] == "no-store"  # data is never cached
    web = Path(__file__).resolve().parents[2] / "web"
    if (web / "index.html").exists():  # the UI is served when the folder is there
        r = client.get("/")
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"


def test_ops_preview_and_scope_for_the_organize_page(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lib = Library(tmp_path / "music")
    for i in (1, 2, 3):
        lib.add(f"A/LP/0{i}.flac", title=f"live: song {i}", artists=["Band"], album="LP")
    lib.add("B/Other/01.flac", title="live: other", artists=["Other"], album="Other")
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    scan(get_engine(), [lib.root])

    everything = client.get("/api/ops/scope").json()
    assert everything["total"] == 4 and not everything["truncated"]
    folder = client.get("/api/ops/scope", params={"folder": str(lib.root / "A")}).json()
    assert folder["total"] == 3 and set(folder["ids"]) < set(everything["ids"])
    assert (
        client.get("/api/ops/scope", params={"folder": str(lib.root / "Nope")}).json()["total"] == 0
    )

    body = {"ids": folder["ids"], "params": {"field": "title", "find": "live: "}}
    p = client.post("/api/ops/find_replace/preview", json=body).json()
    assert p["patches"] == 3 and p["more"] == 0 and p["skipped"] == 0
    first = p["examples"][0]
    assert first["changes"] == [{"field": "title", "old": "live: song 1", "new": "song 1"}]
    assert first["rename_to"] is None
    # nothing was staged by looking
    assert client.get("/api/changesets").json() == []

    renamed = client.post(
        "/api/ops/rename_from_tags/preview",
        json={"ids": folder["ids"], "params": {"template": "{track:02} {title}"}},
    ).json()
    assert renamed["examples"] and renamed["examples"][0]["rename_to"].endswith(".flac")
    assert client.post("/api/ops/nope/preview", json=body).status_code == 422
    assert (
        client.post("/api/ops/find_replace/preview", json={"ids": [], "params": {}}).status_code
        == 422
    )
