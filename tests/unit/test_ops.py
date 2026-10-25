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


# ---- rename from tags ----------------------------------------------------------------------
from overture.ops.rename import clean_component, rename_from_tags, render, validate_template  # noqa: E402

TAGS = {
    "title": "Song: A/B?",
    "artists": ["Band", "Guest"],
    "album": "The LP",
    "album_artists": [],
    "track_number": 3,
    "disc_number": 2,
    "date": "1999-05-04",
    "genres": ["Rock"],
}


def test_render_placeholders_padding_and_fallbacks() -> None:
    assert render("{track:02} - {title}", TAGS) == "03 - Song: A/B?"
    assert (
        render("{albumartist|artist}", TAGS) == "Band"
    )  # album artist falls back to the first artist
    assert render("{genre|Unknown}", {"genres": []}) == "Unknown"
    assert render("{year} {album} [{artists}]", TAGS) == "1999 The LP [Band, Guest]"
    assert render("{track:03}", {}) == "" and render("plain", TAGS) == "plain"


def test_clean_component_makes_names_safe() -> None:
    assert clean_component('AC/DC: "Back" in <Black>?') == 'AC_DC_ "Back" in _Black__'.replace(
        '"', "_"
    )
    assert clean_component("  ..hidden.. ") == "hidden" and clean_component("...") == "_"
    assert clean_component("a\x00b\tc") == "a_b_c"
    assert len(clean_component("é" * 500).encode()) <= 200
    assert clean_component("é") == "é"  # NFC


@pytest.mark.parametrize(
    "template,move",
    [
        ("", False),
        ("{title}/{track}", False),
        ("{title}/../x", True),
        ("no placeholder", False),
        ("{}", False),
        ("{nope|title}", False),
        ("a//{title}", True),
    ],
)
def test_template_validation(template: str, move: bool) -> None:
    with pytest.raises(OpError):
        validate_template(template, move=move)


def test_rename_in_place_keeps_folder_and_extension() -> None:
    t = OpTrack(1, "/m/Band/LP/old name.FLAC", "k", TAGS, "/m")
    result = rename_from_tags([t], template="{track:02} - {title}", exists=lambda p: False)
    assert result.renames == {"/m/Band/LP/old name.FLAC": "/m/Band/LP/03 - Song_ A_B_.FLAC"}


def test_rename_with_move_builds_folders_under_the_library_root() -> None:
    t = OpTrack(1, "/m/messy/x.mp3", "k", TAGS, "/m")
    result = rename_from_tags(
        [t],
        template="{albumartist|artist}/{album} ({year})/{disc:02}-{track:02} {title}",
        move=True,
        exists=lambda p: False,
    )
    assert result.renames == {"/m/messy/x.mp3": "/m/Band/The LP (1999)/02-03 Song_ A_B_.mp3"}


def test_move_puts_the_folder_template_before_the_file_name() -> None:
    t = OpTrack(1, "/m/messy/x.mp3", "k", TAGS, "/m")
    bare = OpTrack(2, "/m/messy/y.mp3", "k", {"title": "Loose"}, "/m")
    result = rename_from_tags(
        [t, bare],
        template="{track:02} {title}",
        move=True,
        folder="{albumartist|artist|Unknown Artist}/{album|Unknown Album}/",
        exists=lambda p: False,
    )
    assert result.renames == {
        "/m/messy/x.mp3": "/m/Band/The LP/03 Song_ A_B_.mp3",
        "/m/messy/y.mp3": "/m/Unknown Artist/Unknown Album/Loose.mp3",
    }
    # a folder template without moving is ignored: the file stays where it is
    stay = rename_from_tags([t], template="{title}", folder="{artist}", exists=lambda p: False)
    assert stay.renames == {"/m/messy/x.mp3": "/m/messy/Song_ A_B_.mp3"}


def test_rename_skips_collisions_and_unchanged_names() -> None:
    a = OpTrack(1, "/m/a/1.flac", "k", {"title": "Same"}, "/m")
    b = OpTrack(2, "/m/a/2.flac", "k", {"title": "Same"}, "/m")
    done = OpTrack(3, "/m/a/Keep.flac", "k", {"title": "Keep"}, "/m")
    taken = OpTrack(4, "/m/a/4.flac", "k", {"title": "Taken"}, "/m")
    result = rename_from_tags(
        [a, b, done, taken], template="{title}", exists=lambda p: p.endswith("Taken.flac")
    )
    assert result.renames == {"/m/a/1.flac": "/m/a/Same.flac"}
    reasons = dict(result.skipped)
    assert "same target" in reasons["/m/a/2.flac"] and "already exists" in reasons["/m/a/4.flac"]


def test_rename_targets_always_stay_inside_the_library_whatever_the_tags_say() -> None:
    import random

    from overture.ops.rename import rename_from_tags

    rng = random.Random(7)
    nasty = [
        "..",
        ".",
        "../..",
        "/etc/passwd",
        "a/b",
        "a\\b",
        "C:\\x",
        "\x00",
        "\n",
        "  ",
        "…",
        "é" * 300,
        "CON",
        "aux.txt",
        "~",
        "$(rm -rf /)",
        "a" * 5000,
        "😀",
        "\u202e",
        " . ",
        "...",
        "x\x1fy",
    ]
    templates = [
        ("{title}", False),
        ("{artist}/{album}/{track:02} {title}", True),
        ("{albumartist|artist|Unknown}/{album|Unknown Album}/{title}", True),
        ("{genre}/{year}/{title}", True),
    ]
    for _ in range(300):
        tags = {
            "title": rng.choice(nasty),
            "artists": [rng.choice(nasty)],
            "album": rng.choice(nasty),
            "genres": [rng.choice(nasty)],
            "date": rng.choice(["1999", "x" * 40, ""]),
            "track_number": rng.choice([None, 1, 99]),
        }
        track = OpTrack(1, "/lib/old/name.flac", "k", tags, "/lib")
        template, move = rng.choice(templates)
        result = rename_from_tags([track], template=template, move=move, exists=lambda p: False)
        for dest in result.renames.values():
            assert dest.startswith("/lib/") and dest.endswith(".flac")
            parts = dest[len("/lib/") :].split("/")
            assert all(p not in ("", ".", "..") for p in parts), dest
            assert all(len(p.encode()) <= 255 for p in parts), dest
            assert all("\x00" not in p and "\\" not in p for p in parts), dest
            dest.encode("utf-8")  # always representable
            if not move:
                assert dest.count("/") == 3  # /lib/old/<name>: never leaves the file's folder


def test_id3_convert_only_touches_tags_in_the_other_version() -> None:
    from overture.ops.id3_convert import id3_convert

    tracks = [
        track(1, path="/m/a/1.mp3", id3_version="2.4"),
        track(2, path="/m/a/2.mp3", id3_version="2.3"),
        track(3, path="/m/a/3.flac", id3_version=None),
    ]
    assert sets(id3_convert(tracks, version="2.3")) == {"1.mp3": {"id3_version": "2.3"}}
    assert sets(id3_convert(tracks, version="2.4")) == {"2.mp3": {"id3_version": "2.4"}}
    with pytest.raises(OpError):
        id3_convert(tracks, version="2.2")


def test_id3_convert_can_split_on_slash_but_keeps_named_values_whole() -> None:
    from overture.ops.id3_convert import id3_convert

    tracks = [
        track(
            1,
            path="/m/a/1.mp3",
            id3_version="2.3",
            artists=["Ke/Pit", "AC/DC"],
            genres=["Soul/Jazz"],
        ),
        track(2, path="/m/a/2.mp3", id3_version="2.4", artists=["A/B"]),
        track(3, path="/m/a/3.mp3", id3_version="2.4", artists=["Solo"]),
    ]
    out = sets(id3_convert(tracks, version="2.4", split=["artists"], keep=["ac/dc"]))
    assert out == {
        "1.mp3": {"artists": ["Ke", "Pit", "AC/DC"], "id3_version": "2.4"},
        "2.mp3": {"artists": ["A", "B"]},
    }
    # nothing is split on the way to 2.3
    assert sets(id3_convert(tracks, version="2.3", split=["artists"])) == {
        "2.mp3": {"id3_version": "2.3"},
        "3.mp3": {"id3_version": "2.3"},
    }
    with pytest.raises(OpError):
        id3_convert(tracks, split=["title"])
