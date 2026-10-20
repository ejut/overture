from overture.library.duplicates import Copy, suggest_keep


def copy(id: int, **kw: object) -> Copy:
    base = dict(
        id=id, path=f"/m/{id}.flac", format="flac", size=30_000_000, length_s=300.0,
        bitrate=800_000, tag_count=8, has_cover=False, added_ns=100, mtime_ns=100,
        title="t", artist="a", album="l", track_number=1,
    )  # fmt: skip
    return Copy(**{**base, **kw})  # type: ignore[arg-type]


def test_lossless_beats_a_higher_bitrate_lossy_file() -> None:
    assert suggest_keep([copy(1, format="mp3", bitrate=320_000, path="/m/1.mp3"), copy(2)]) == 2


def test_then_bitrate_tags_cover_and_age() -> None:
    mp3 = {"format": "mp3"}
    assert suggest_keep([copy(1, **mp3, bitrate=128_000), copy(2, **mp3, bitrate=320_000)]) == 2
    assert suggest_keep([copy(1, **mp3, tag_count=4), copy(2, **mp3, tag_count=9)]) == 2
    assert suggest_keep([copy(1, **mp3), copy(2, **mp3, has_cover=True)]) == 2
    assert suggest_keep([copy(1, **mp3, added_ns=500), copy(2, **mp3, added_ns=100)]) == 2
    # a few kbps of difference is not a reason to pick a file
    assert (
        suggest_keep(
            [copy(1, **mp3, bitrate=320_000, tag_count=9), copy(2, **mp3, bitrate=325_000)]
        )
        == 1
    )
