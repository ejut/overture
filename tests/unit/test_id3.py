from pathlib import Path

from mutagen.id3 import APIC, COMM, ID3, TCON, TIT2, TPE1

from overture.domain.models import TagPatch
from overture.tagio.registry import read_tags, write_tags


def test_new_tag_is_v24(mp3_file: Path) -> None:
    write_tags(mp3_file, TagPatch(path=mp3_file, set={"title": "x"}))
    assert ID3(mp3_file).version[:2] == (2, 4)


def test_preserves_unknown_frames(mp3_file: Path) -> None:
    tags = ID3()
    tags.add(TIT2(encoding=3, text=["Old"]))
    tags.add(COMM(encoding=3, lang="eng", desc="", text=["a comment"]))
    tags.add(APIC(encoding=3, mime="image/png", type=3, desc="", data=b"\x89PNG-fake"))
    tags.save(mp3_file)

    write_tags(mp3_file, TagPatch(path=mp3_file, set={"title": "New"}))

    tags = ID3(mp3_file)
    assert tags["TIT2"].text == ["New"]
    assert tags["COMM::eng"].text == ["a comment"]
    assert tags["APIC:"].data == b"\x89PNG-fake"


def test_v23_file_stays_v23(mp3_file: Path) -> None:
    tags = ID3()
    tags.add(TIT2(encoding=1, text=["Old"]))
    tags.save(mp3_file, v2_version=3)

    write_tags(
        mp3_file,
        TagPatch(path=mp3_file, set={"title": "Ünï", "artists": ["A", "B"], "date": "2020-01-02"}),
    )

    assert ID3(mp3_file).version[:2] == (2, 3)
    tags = read_tags(mp3_file)
    assert tags.title == "Ünï" and tags.date == "2020-01-02"
    assert tags.artists == ["A/B"]  # documented v2.3 limitation


def test_v24_multi_value_is_real_list(mp3_file: Path) -> None:
    write_tags(mp3_file, TagPatch(path=mp3_file, set={"artists": ["AC/DC", "B"]}))
    assert ID3(mp3_file)["TPE1"].text == ["AC/DC", "B"]
    assert read_tags(mp3_file).artists == ["AC/DC", "B"]


def test_reads_numeric_genre_reference(mp3_file: Path) -> None:
    tags = ID3()
    tags.add(TCON(encoding=3, text=["(17)"]))
    tags.add(TPE1(encoding=3, text=["Someone"]))
    tags.save(mp3_file)
    assert read_tags(mp3_file).genres == ["Rock"]


def test_total_without_number_rejected(mp3_file: Path) -> None:
    import pytest

    from overture.tagio.base import TagWriteError

    before = mp3_file.read_bytes()
    with pytest.raises(TagWriteError):
        write_tags(mp3_file, TagPatch(path=mp3_file, set={"track_total": 9}))
    assert mp3_file.read_bytes() == before


def _raw(path: Path) -> tuple[tuple[int, ...], dict[str, list[str]]]:
    tags = ID3(path, translate=False)
    return tags.version[:2], {k: [str(t) for t in v.text] for k, v in tags.items() if k[0] == "T"}


def test_convert_to_v23_and_back(mp3_file: Path) -> None:
    write_tags(
        mp3_file,
        TagPatch(path=mp3_file, set={"title": "T", "date": "1995-08-01", "artists": ["A", "B"]}),
    )
    assert read_tags(mp3_file).id3_version == "2.4"

    write_tags(mp3_file, TagPatch(path=mp3_file, set={"id3_version": "2.3"}))
    version, frames = _raw(mp3_file)
    assert version == (2, 3)
    assert frames["TYER"] == ["1995"] and frames["TDAT"] == ["0108"] and "TDRC" not in frames
    tags = read_tags(mp3_file)
    assert tags.id3_version == "2.3" and tags.date == "1995-08-01" and tags.artists == ["A/B"]

    write_tags(mp3_file, TagPatch(path=mp3_file, set={"id3_version": "2.4"}))
    version, frames = _raw(mp3_file)
    assert version == (2, 4) and frames["TDRC"] == ["1995-08-01"] and "TYER" not in frames


def test_setting_decides_the_version_written(mp3_file: Path) -> None:
    from overture import config

    write_tags(mp3_file, TagPatch(path=mp3_file, set={"title": "T"}))
    config.set_overrides({"id3_version": "2.3"})
    try:
        write_tags(mp3_file, TagPatch(path=mp3_file, set={"date": "2001"}))
        assert ID3(mp3_file).version[:2] == (2, 3)
        config.set_overrides({"id3_version": "keep"})
        write_tags(mp3_file, TagPatch(path=mp3_file, set={"title": "U"}))
        assert ID3(mp3_file).version[:2] == (2, 3)  # keep: an existing 2.3 tag stays 2.3
        config.set_overrides({"id3_version": "2.4"})
        write_tags(mp3_file, TagPatch(path=mp3_file, set={"title": "V"}))
        assert ID3(mp3_file).version[:2] == (2, 4)
    finally:
        config.set_overrides({})


def test_month_only_date_in_v23_keeps_the_year(mp3_file: Path) -> None:
    write_tags(mp3_file, TagPatch(path=mp3_file, set={"title": "T", "id3_version": "2.3"}))
    write_tags(mp3_file, TagPatch(path=mp3_file, set={"date": "1996-03"}))
    assert read_tags(mp3_file).date == "1996"


def test_id3_version_is_refused_for_other_formats(tmp_path: Path) -> None:
    import shutil

    import pytest

    from overture.tagio.base import TagWriteError

    src = Path(__file__).parents[1] / "fixtures"
    flac = next(src.glob("*.flac"), None)
    if flac is None:
        pytest.skip("no flac fixture")
    copy = tmp_path / flac.name
    shutil.copy(flac, copy)
    with pytest.raises(TagWriteError):
        write_tags(copy, TagPatch(path=copy, set={"id3_version": "2.3"}))
