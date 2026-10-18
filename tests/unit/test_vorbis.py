from pathlib import Path

from mutagen.flac import FLAC, Picture

from overture.domain.models import TagPatch
from overture.tagio.registry import read_tags, write_tags


def test_reads_legacy_conventions(flac_file: Path) -> None:
    audio = FLAC(flac_file)
    audio.add_tags()
    audio["tracknumber"] = ["03/12"]
    audio["totaldiscs"] = ["2"]
    audio["discnumber"] = ["1"]
    audio["album artist"] = ["VA"]
    audio["year"] = ["1999"]
    audio.save()
    tags = read_tags(flac_file)
    assert (tags.track_number, tags.track_total) == (3, 12)
    assert (tags.disc_number, tags.disc_total) == (1, 2)
    assert tags.album_artists == ["VA"] and tags.date == "1999"


def test_preserves_unknown_tags_and_pictures(flac_file: Path) -> None:
    audio = FLAC(flac_file)
    audio.add_tags()
    audio["REPLAYGAIN_TRACK_GAIN"] = ["-6.5 dB"]
    audio["tracknumber"] = ["3/12"]
    pic = Picture()
    pic.type, pic.mime, pic.data = 3, "image/png", b"\x89PNG-fake"
    audio.add_picture(pic)
    audio.save()

    write_tags(flac_file, TagPatch(path=flac_file, set={"title": "T", "track_number": 4}))

    audio = FLAC(flac_file)
    assert audio["replaygain_track_gain"] == ["-6.5 dB"]
    assert [p.data for p in audio.pictures] == [b"\x89PNG-fake"]
    # legacy "3/12" was normalized into separate keys, total preserved
    assert audio["tracknumber"] == ["4"] and audio["tracktotal"] == ["12"]


def test_aliases_removed_on_write(flac_file: Path) -> None:
    audio = FLAC(flac_file)
    audio.add_tags()
    audio["totaltracks"] = ["5"]
    audio["year"] = ["1999"]
    audio.save()
    write_tags(flac_file, TagPatch(path=flac_file, set={"track_total": 8, "date": "2005"}))
    audio = FLAC(flac_file)
    assert "totaltracks" not in audio and "year" not in audio
    assert audio["tracktotal"] == ["8"] and audio["date"] == ["2005"]
