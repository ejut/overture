import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import Engine

from overture.providers.base import Candidate, ProviderError, Release, ReleaseTrack
from overture.providers.cache import ResponseCache
from overture.providers.matcher import LocalTrack, assess, match_tracks, similarity
from overture.providers.musicbrainz import MusicBrainzClient, lucene_escape
from overture.providers.ratelimit import RateLimiter

RID = "e8c3ff98-75f0-383f-a7d1-35db67661d89"

SEARCH = {
    "releases": [
        {
            "id": RID,
            "score": 100,
            "title": "OK Computer",
            "date": "1997-06-16",
            "country": "GB",
            "track-count": 12,
            "artist-credit": [{"name": "Radiohead", "artist": {"name": "Radiohead"}}],
        },
        {"id": "x", "title": "bad", "track-count": "n/a"},
    ]
}
RELEASE = {
    "id": RID,
    "title": "OK Computer",
    "date": "1997-06-16",
    "country": "GB",
    "artist-credit": [{"name": "Radiohead", "artist": {"name": "Radiohead"}}],
    "media": [
        {
            "position": 1,
            "tracks": [
                {
                    "position": 1,
                    "title": "Airbag",
                    "length": 284400,
                    "artist-credit": [{"name": "Radiohead", "artist": {"name": "Radiohead"}}],
                    "recording": {"id": "rec-1", "title": "Airbag"},
                },
                {"position": 2, "title": "Paranoid Android", "recording": {"id": "rec-2"}},
            ],
        }
    ],
}


def transport(seen: list[httpx.Request] | None = None, status: int = 200, body: Any = None):  # type: ignore[no-untyped-def]
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if status != 200:
            return httpx.Response(status)
        payload = (
            body if body is not None else (RELEASE if "/release/" in request.url.path else SEARCH)
        )
        return httpx.Response(200, json=payload)

    return httpx.MockTransport(handler)


def client(t: httpx.MockTransport, cache: ResponseCache | None = None) -> MusicBrainzClient:
    return MusicBrainzClient(
        "Overture-test/0.1 (t@example.org)",
        base_url="https://mb.test/ws/2",
        cache=cache,
        limiter=RateLimiter(0),
        transport=t,
        sleep=lambda _s: None,
    )


def test_search_parses_candidates_and_tolerates_odd_fields() -> None:
    seen: list[httpx.Request] = []
    found = client(transport(seen)).search_releases('AC/DC "live"', "Back in Black")
    q = seen[0].url.params
    assert q["fmt"] == "json" and q["limit"] == "25"
    assert 'release:"Back in Black"' in q["query"] and r'artist:"AC\/DC \"live\""' in q["query"]
    assert seen[0].headers["user-agent"].startswith("Overture-test")
    good, odd = found
    assert (good.id, good.artists, good.date, good.track_count, good.score) == (
        RID,
        ["Radiohead"],
        "1997-06-16",
        12,
        100,
    )
    assert odd.track_count == 0 and odd.artists == []


def test_get_release_flattens_media() -> None:
    release = client(transport()).get_release(RID)
    assert release.disc_totals == {1: 2} and release.artists == ["Radiohead"]
    first, second = release.tracks
    assert (first.disc, first.number, first.title, first.recording_id, first.length_ms) == (
        1,
        1,
        "Airbag",
        "rec-1",
        284400,
    )
    assert second.artists == [] and second.recording_id == "rec-2"


def test_get_release_rejects_non_uuid_ids() -> None:
    with pytest.raises(ProviderError):
        client(transport()).get_release("../../etc")


@pytest.mark.parametrize(
    "status,text", [(503, "rate"), (429, "rate"), (404, "does not know"), (500, "500")]
)
def test_http_errors_become_provider_errors(status: int, text: str) -> None:
    with pytest.raises(ProviderError, match=text):
        client(transport(status=status)).get_release(RID)


def test_a_throttled_request_is_retried_with_growing_waits_then_gives_up() -> None:
    calls: list[int] = []
    sleeps: list[float] = []

    def flaky(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(503, headers={"retry-after": "3"})
        return httpx.Response(200, json=RELEASE)

    c = MusicBrainzClient(
        "UA (t@example.org)",
        limiter=RateLimiter(0),
        transport=httpx.MockTransport(flaky),
        sleep=sleeps.append,
    )
    assert c.get_release(RID).title == "OK Computer"
    assert len(calls) == 2 and sleeps == [3.0]

    calls.clear()
    always = httpx.MockTransport(lambda r: (calls.append(1), httpx.Response(503))[1])
    c2 = MusicBrainzClient(
        "UA (t@example.org)", limiter=RateLimiter(0), transport=always, sleep=sleeps.append
    )
    with pytest.raises(ProviderError, match="rate"):
        c2.get_release(RID)
    assert len(calls) == 4 and sleeps[-3:] == [2.0, 4.0, 8.0]


BUSY = {"retry-after": "1", "x-ratelimit-who": "global", "x-ratelimit-zone": "global"}


def test_a_busy_server_is_retried_after_its_pause_without_slowing_us_down() -> None:
    calls: list[int] = []
    sleeps: list[float] = []
    limiter = RateLimiter(1.0)

    def shedding(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) <= 5:  # five refusals in a row: more than a limit on us would get
            return httpx.Response(503, headers=BUSY)
        return httpx.Response(200, json=RELEASE)

    c = MusicBrainzClient(
        "UA (t@example.org)",
        limiter=limiter,
        transport=httpx.MockTransport(shedding),
        sleep=sleeps.append,
    )
    limiter.wait = lambda: None  # type: ignore[method-assign]
    assert c.get_release(RID).title == "OK Computer"
    assert len(calls) == 6 and sleeps == [1.0] * 5
    assert limiter.interval == 1.0  # load shedding is not about our pace


def test_a_server_busy_for_too_long_says_so() -> None:
    sleeps: list[float] = []
    always = httpx.MockTransport(lambda r: httpx.Response(503, headers=BUSY))
    c = MusicBrainzClient(
        "UA (t@example.org)", limiter=RateLimiter(0), transport=always, sleep=sleeps.append
    )
    with pytest.raises(ProviderError, match="too busy"):
        c.get_release(RID)
    assert sum(sleeps) <= 45


def test_network_and_json_failures_do_not_leak_details() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("secret detail", request=request)

    with pytest.raises(ProviderError) as exc:
        client(httpx.MockTransport(boom)).get_release(RID)
    assert "secret" not in str(exc.value)
    garbled = httpx.MockTransport(lambda r: httpx.Response(200, content=b"<html>"))
    with pytest.raises(ProviderError, match="unreadable"):
        client(garbled).get_release(RID)


def test_responses_are_cached(engine: Engine) -> None:
    seen: list[httpx.Request] = []
    c = client(transport(seen), ResponseCache(engine, timedelta(days=1)))
    c.get_release(RID)
    c.get_release(RID)
    c.search_releases("a", "b")
    c.search_releases("a", "b")
    assert len(seen) == 2
    expired = client(transport(seen), ResponseCache(engine, timedelta(seconds=-1)))
    expired.get_release(RID)
    assert len(seen) == 3


def test_rate_limiter_spaces_calls() -> None:
    import time

    limiter = RateLimiter(0.15)
    start = time.monotonic()
    for _ in range(3):
        limiter.wait()
    assert time.monotonic() - start >= 0.28


def test_lucene_escape() -> None:
    assert lucene_escape('a"b\\c+d') == 'a\\"b\\\\c\\+d'


def release(*titles: str, discs: int = 1) -> Release:
    tracks = []
    per_disc = len(titles) // discs
    for i, title in enumerate(titles):
        tracks.append(
            ReleaseTrack(
                disc=i // per_disc + 1,
                number=i % per_disc + 1,
                title=title,
                artists=["A"],
                recording_id=f"r{i}",
            )
        )
    return Release(
        "rel", "LP", ["A"], "2000", None, tracks, {d + 1: per_disc for d in range(discs)}
    )


def test_similarity() -> None:
    assert similarity("Crème Brûlée", "creme brulee") == 1.0
    assert (
        similarity("", "x") == 0.0 and 0.8 < similarity("Paranoid Android", "Paranoid Androyd") < 1
    )


def test_guest_credits_do_not_stop_titles_from_matching() -> None:
    plain = "Instant Crush"
    for credited in (
        "Instant Crush (feat. Julian Casablancas)",
        "Instant Crush [ft. Julian Casablancas]",
        "Instant Crush feat. Julian Casablancas",
        "Instant Crush (featuring Julian Casablancas)",
    ):
        assert similarity(credited, plain) == 1.0 == similarity(plain, credited)
    assert similarity("Song (Live)", "Song") < 1  # other brackets still count
    assert similarity("(feat. X)", "(feat. X)") == 1.0  # nothing left after stripping: keep it


def test_matcher_by_position_title_and_fuzzy() -> None:
    rel = release("Airbag", "Paranoid Android", "Lucky")
    by_position = [LocalTrack(1, "Airbag", 1, None), LocalTrack(2, "Paranoid Android", 2, None)]
    assert {k: v.title for k, v in match_tracks(by_position, rel).items()} == {
        1: "Airbag",
        2: "Paranoid Android",
    }

    wrong_numbers = [
        LocalTrack(1, "Lucky", 1, None),
        LocalTrack(2, "airbag", 3, None),
    ]  # numbers disagree
    assert {k: v.title for k, v in match_tracks(wrong_numbers, rel).items()} == {
        1: "Lucky",
        2: "Airbag",
    }

    typo = [LocalTrack(7, "Paranoid Androyd", None, None)]
    assert match_tracks(typo, rel)[7].title == "Paranoid Android"
    assert match_tracks([LocalTrack(9, "Something Else", None, None)], rel) == {}


def test_matcher_never_reuses_a_release_track_and_handles_discs() -> None:
    rel = release("a1", "a2", "b1", "b2", discs=2)
    local = [LocalTrack(1, "b1", 1, 2), LocalTrack(2, "a1", 1, 1), LocalTrack(3, "a1", 1, 1)]
    matched = match_tracks(local, rel)
    assert matched[1].title == "b1" and matched[2].title == "a1" and 3 not in matched


def test_assess_prefers_fully_matched_releases() -> None:
    local = [LocalTrack(i, t, i + 1, None) for i, t in enumerate(["Airbag", "Paranoid Android"])]
    good = Candidate("g", "OK Computer", [], None, None, 2, 90)
    bad = Candidate("b", "OK Computer", [], None, None, 27, 100)
    a_good = assess(local, good, release("Airbag", "Paranoid Android"))
    a_bad = assess(local, bad, release(*[f"t{i}" for i in range(27)]))
    assert a_good.matched == 2 and a_bad.matched == 0 and a_good.score > a_bad.score
    assert assess(local, good, None).count_equal and not assess(local, bad, None).count_equal


def test_cache_file_is_json_serialisable(engine: Engine, tmp_path: Path) -> None:
    cache = ResponseCache(engine, timedelta(days=1))
    cache.put("k", {"a": [1, {"b": None}]})
    assert json.dumps(cache.get("k")) == '{"a": [1, {"b": null}]}'


@pytest.mark.parametrize(
    "folder,expected",
    [
        ("The Who - Sell Out (1967)", ("The Who", "Sell Out")),
        ("Radiohead - OK Computer [FLAC]", ("Radiohead", "OK Computer")),
        ("Pink Floyd - The Wall (1979) [320]", ("Pink Floyd", "The Wall")),
        ("1967 - Sell Out", (None, "Sell Out")),
        ("OK Computer", (None, "OK Computer")),
        ("Björk - Post (Deluxe Edition) (1995)", ("Björk", "Post")),
        ("Weezer - Weezer (Blue Album)", ("Weezer", "Weezer (Blue Album)")),  # real title kept
        ("Daft_Punk - Random_Access_Memories", ("Daft Punk", "Random Access Memories")),
        ("A - B - C", ("A", "B - C")),
    ],
)
def test_clean_folder_name(folder: str, expected: tuple[str | None, str]) -> None:
    from overture.providers.enrich import clean_folder_name

    assert clean_folder_name(folder) == expected


def test_guess_prefers_tags_then_folder_names_and_ignores_the_library_root(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from overture.providers.enrich import guess_search

    root = tmp_path / "music"
    album_dir = root / "The Who - Sell Out (1967)"
    album_dir.mkdir(parents=True)

    def row(**tags: object) -> SimpleNamespace:
        return SimpleNamespace(tags=dict(tags), folder=str(album_dir))

    # no album tag, artist tag present: folder gives the album, tags give the artist
    assert guess_search([row(artists=["The Who"])], [root]) == ("The Who", "Sell Out", "1967")
    # neither tag: both from the folder name
    assert guess_search([row()], [root]) == ("The Who", "Sell Out", "1967")
    # a folder name without an artist: the parent folder is used, unless it is the library root
    plain = root / "Sell Out"
    plain.mkdir()
    no_artist = SimpleNamespace(tags={}, folder=str(plain))
    assert guess_search([no_artist], [root]) == ("", "Sell Out", "")
    nested = tmp_path / "music" / "The Who" / "Sell Out"
    nested.mkdir(parents=True)
    assert guess_search([SimpleNamespace(tags={}, folder=str(nested))], [root]) == (
        "The Who",
        "Sell Out",
        "",
    )
    # tags win when present
    assert guess_search([row(artists=["X"], album="Real Title", date="1999-01-01")], [root]) == (
        "X",
        "Real Title",
        "1999",
    )


def test_parse_folder_name_year_hint() -> None:
    from overture.providers.enrich import parse_folder_name

    assert parse_folder_name("The Who - Sell Out (1967) [FLAC]") == ("The Who", "Sell Out", "1967")
    assert parse_folder_name("1967 - Sell Out") == (None, "Sell Out", "1967")
    assert parse_folder_name("Sell Out") == (None, "Sell Out", None)
    assert parse_folder_name("Abba - 1999 (Remastered 2001)") == (
        "Abba",
        "1999",
        "2001",
    )  # a title, not a year


def test_year_is_added_to_the_search_only_when_it_is_a_year() -> None:
    seen: list[str] = []

    def spy(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params.get("query", ""))
        return httpx.Response(200, json=SEARCH)

    c = MusicBrainzClient(
        "UA (t@example.org)", limiter=RateLimiter(0), transport=httpx.MockTransport(spy)
    )
    c.search_releases("The Who", "Sell Out", year="1967")
    c.search_releases("The Who", "Sell Out", year="19x7")
    c.search_releases("The Who", "Sell Out")
    assert seen[0].endswith("AND date:1967") and "date:" not in seen[1] and "date:" not in seen[2]


def test_find_artist_requires_an_exact_name() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/artist"):
            return httpx.Response(
                200, json={"artists": [{"id": RID, "name": "Radiohead Tribute", "score": 100}]}
            )
        raise AssertionError("must not look up a near miss")

    assert client(httpx.MockTransport(handler)).find_artist("Radiohead") is None
    assert client(httpx.MockTransport(handler)).find_artist("  ") is None


def test_throttling_slows_the_limiter_and_success_eases_it_back() -> None:
    limiter = RateLimiter(1.0, ceiling=4.0)
    limiter.throttled()
    assert limiter.interval == 2.0
    limiter.throttled()
    limiter.throttled()
    assert limiter.interval == 4.0  # the ceiling
    for _ in range(60):
        limiter.accepted()
    assert limiter.interval == 1.0


@pytest.mark.parametrize(
    "album,expected",
    [
        ("30 Greatest Hits [Disc 1]", "30 Greatest Hits"),
        ("The Wall (CD 2)", "The Wall"),
        ("Sign o' the Times - Disc 2", "Sign o' the Times"),
        ("Mellon Collie CD1", "Mellon Collie"),
        ("Disc 1", "Disc 1"),  # nothing else left: keep it
        ("1984", "1984"),
        ("Discovery", "Discovery"),
    ],
)
def test_disc_markers_are_left_out_of_the_search(album: str, expected: str) -> None:
    from overture.providers.enrich import without_disc

    assert without_disc(album) == expected
