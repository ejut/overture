import pytest

from overture.ops import OpError, OpTrack
from overture.ops.find_replace import find_replace
from overture.ops.renumber import renumber
from overture.ops.templates import change_case, compile_pattern, from_filename


def track(i: int, path: str = "", album: str = "a", **tags: object) -> OpTrack:
    return OpTrack(i, path or f"/m/{album}/{i}.flac", album, dict(tags))


def sets(result) -> dict[str, dict]:  # type: ignore[no-untyped-def,type-arg]
    return {p.path.name: p.set for p in result.patches}


def test_find_replace_literal_is_case_insensitive_and_does_not_treat_backslashes_specially() -> (
    None
):
    tracks = [
        track(1, title="Hello World"),
        track(2, title="nothing"),
        track(3, title="HELLO again"),
    ]
    result = find_replace(tracks, field="title", find="hello", replace=r"\1 (live)")
    assert sets(result) == {
        "1.flac": {"title": r"\1 (live) World"},
        "3.flac": {"title": r"\1 (live) again"},
    }


def test_find_replace_regex_groups_case_and_whole_value() -> None:
    tracks = [track(1, title="Track 07 - Song")]
    out = find_replace(
        tracks, field="title", find=r"^Track (\d+) - (.*)$", replace=r"\2 [\1]", regex=True
    )
    assert sets(out) == {"1.flac": {"title": "Song [07]"}}
    assert find_replace(tracks, field="title", find="track", case_sensitive=True).patches == []
    whole = find_replace(
        [track(1, title="Live"), track(2, title="Live at X")],
        field="title",
        find="live",
        replace="Studio",
        whole_value=True,
    )
    assert sets(whole) == {"1.flac": {"title": "Studio"}}


def test_find_replace_list_fields_and_removal() -> None:
    tracks = [track(1, artists=["feat. A", "B"]), track(2, genres=["Rock"])]
    result = find_replace(tracks, field="artists", find="feat. ", replace="")
    assert sets(result) == {"1.flac": {"artists": ["A", "B"]}}
    blank = find_replace([track(3, title="x")], field="title", find="x", replace="")
    assert blank.patches[0].clear == ["title"] and blank.patches[0].set == {}


@pytest.mark.parametrize(
    "kwargs",
    [
        {"field": "track_number", "find": "1"},
        {"field": "title", "find": ""},
        {"field": "title", "find": "(", "regex": True},
        {"field": "title", "find": "a", "replace": r"\9", "regex": True},
    ],
)
def test_find_replace_rejects_bad_input(kwargs: dict) -> None:  # type: ignore[type-arg]
    with pytest.raises(OpError):
        find_replace([track(1, title="a")], **kwargs)


def test_renumber_per_album_and_disc_in_natural_order() -> None:
    tracks = [
        track(1, "/m/x/10 b.flac", "x"),
        track(2, "/m/x/2 a.flac", "x"),
        track(3, "/m/x/1 c.flac", "x"),
        track(4, "/m/y/z.flac", "y", disc_number=2),
        track(5, "/m/y/a.flac", "y", disc_number=1),
    ]
    out = renumber(tracks)
    numbers = {p.path.name: (p.set["track_number"], p.set["track_total"]) for p in out.patches}
    assert numbers == {
        "1 c.flac": (1, 3),
        "2 a.flac": (2, 3),
        "10 b.flac": (3, 3),
        "z.flac": (1, 1),
        "a.flac": (1, 1),
    }


def test_renumber_orders_start_and_total() -> None:
    tracks = [
        track(1, "/m/a/x.flac", title="Zed", track_number=2),
        track(2, "/m/a/y.flac", title="Alpha"),
        track(3, "/m/a/z.flac", title="Mid", track_number=1),
    ]
    by_title = {p.path.name: p.set["track_number"] for p in renumber(tracks, order="title").patches}
    assert by_title == {"y.flac": 1, "z.flac": 2, "x.flac": 3}
    current = {
        p.path.name: p.set
        for p in renumber(tracks, order="current", start=0, set_total=False).patches
    }
    assert current == {
        "z.flac": {"track_number": 0},
        "x.flac": {"track_number": 1},
        "y.flac": {"track_number": 2},
    }
    for bad in ({"order": "random"}, {"start": -1}):
        with pytest.raises(OpError):
            renumber(tracks, **bad)


def test_pattern_compilation_and_errors() -> None:
    rx, names = compile_pattern("{track} - {artist} - {title}")
    assert names == ["track", "artist", "title"] and rx.match("01 - Band - Song")
    for bad in ("no placeholders", "{nope}", "{title} {title}"):
        with pytest.raises(OpError):
            compile_pattern(bad)
    assert compile_pattern("{skip}-{skip}-{title}")  # skip may repeat


def test_from_filename_fills_tags_and_reports_misses() -> None:
    tracks = [track(1, "/m/Band/07 - Band - Song (Live).flac"), track(2, "/m/Band/cover art.flac")]
    result = from_filename(tracks, pattern="{track} - {artist} - {title}")
    assert sets(result) == {
        "07 - Band - Song (Live).flac": {
            "track_number": 7,
            "artists": ["Band"],
            "title": "Song (Live)",
        }
    }
    assert result.skipped[0][0].endswith("cover art.flac")
    folder = from_filename(
        [track(3, "/m/2001 - The LP/03 Song.flac")],
        pattern="{year} - {album}/{track} {title}",
        use_folder=False,
    )
    assert folder.patches == []
    both = from_filename(
        [track(3, "/m/LP/03 Song.flac")], pattern="{album}/{track} {title}", use_folder=True
    )
    assert sets(both) == {"03 Song.flac": {"album": "LP", "track_number": 3, "title": "Song"}}


def test_change_case_styles() -> None:
    tags = {
        "title": "the lord OF the rings",
        "artists": ["ACDC", "pink floyd"],
        "album": "A TALE of two",
    }
    tracks = [OpTrack(1, "/m/a/1.flac", "a", tags)]
    fields = ["title", "artists", "album"]

    def run(style: str) -> dict:  # type: ignore[type-arg]
        return change_case(tracks, fields=fields, style=style).patches[0].set

    assert run("lower")["title"] == "the lord of the rings"
    assert run("upper")["artists"] == ["ACDC", "PINK FLOYD"]
    assert run("title") == {
        "title": "The Lord of the Rings",
        "artists": ["Acdc", "Pink Floyd"],
        "album": "A Tale of Two",
    }
    assert run("sentence")["title"] == "The lord of the rings"
    already = [track(2, title="Fine")]
    assert change_case(already, fields=["title"], style="title").patches == []
    for bad in (
        {"fields": ["title"], "style": "loud"},
        {"fields": ["track_number"], "style": "lower"},
        {"fields": [], "style": "lower"},
    ):
        with pytest.raises(OpError):
            change_case(tracks, **bad)
