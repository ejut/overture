"""Behaviour shared by every format handler, run against FLAC and MP3."""

import os
from pathlib import Path

import pytest

from overture.domain.models import TagPatch, TrackTags
from overture.tagio.base import TagWriteError, UnsupportedFormatError
from overture.tagio.registry import SUPPORTED_EXTENSIONS, read_tags, write_tags
from tests.conftest import AUDIO_FIXTURES

MBID = "9f1c2a3e-1111-4222-8333-444455556666"
FULL = {
    "title": "Café Müller – 愛",
    "artists": ["Artist A", "Artist B"],
    "album": "The Album",
    "album_artists": ["Various Artists"],
    "genres": ["Rock", "Jazz"],
    "composers": ["Composer One", "Composer Two"],
    "comment": "Ripped from CD, 2004",
    "compilation": True,
    "track_number": 3,
    "track_total": 12,
    "disc_number": 1,
    "disc_total": 2,
    "date": "2021-06-15",
    "musicbrainz_recordingid": MBID,
    "musicbrainz_albumid": "0a0a0a0a-2222-4333-8444-555566667777",
}


@pytest.fixture(params=AUDIO_FIXTURES)
def audio(request: pytest.FixtureRequest) -> Path:
    return request.getfixturevalue(request.param)


def write(path: Path, **set_: object) -> None:
    write_tags(path, TagPatch(path=path, set=set_))


def test_untagged_file_reads_empty(audio: Path) -> None:
    assert read_tags(audio) == TrackTags()


def read_content(path: Path) -> TrackTags:
    """The tags without the ID3 version, which only ID3 files have."""
    return read_tags(path).model_copy(update={"id3_version": None})


def test_full_round_trip(audio: Path) -> None:
    write(audio, **FULL)
    assert read_content(audio) == TrackTags(**FULL)


def test_patch_only_touches_named_fields(audio: Path) -> None:
    write(audio, **FULL)
    write(audio, title="New Title")
    assert read_content(audio) == TrackTags(**{**FULL, "title": "New Title"})


def test_clear_removes_fields(audio: Path) -> None:
    write(audio, **FULL)
    clear = ["album", "genres", "track_number", "track_total"]
    write_tags(audio, TagPatch(path=audio, clear=clear))
    tags = read_tags(audio)
    assert tags.album is None and tags.genres == []
    assert tags.track_number is None and tags.track_total is None
    assert tags.disc_number == 1 and tags.title == FULL["title"]


def test_changing_track_number_keeps_total(audio: Path) -> None:
    write(audio, track_number=1, track_total=9)
    write(audio, track_number=2)
    tags = read_tags(audio)
    assert (tags.track_number, tags.track_total) == (2, 9)


def test_empty_patch_leaves_file_untouched(audio: Path) -> None:
    before = audio.read_bytes()
    write_tags(audio, TagPatch(path=audio))
    assert audio.read_bytes() == before


def test_no_temp_files_left_behind(audio: Path) -> None:
    write(audio, title="x")
    assert os.listdir(audio.parent) == [audio.name]


def test_audio_stream_is_unchanged(audio: Path) -> None:
    import mutagen

    length = mutagen.File(audio).info.length
    write(audio, **FULL)
    assert mutagen.File(audio).info.length == length


def test_invalid_patch_does_not_touch_file(audio: Path) -> None:
    before = audio.read_bytes()
    with pytest.raises(ValueError):
        write(audio, date="not a date")
    assert audio.read_bytes() == before


def test_write_failure_leaves_original(audio: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = audio.read_bytes()
    from overture.tagio import registry

    handler = registry.get_handler(audio)
    monkeypatch.setattr(handler, "_apply", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        write(audio, title="x")
    assert audio.read_bytes() == before
    assert os.listdir(audio.parent) == [audio.name]


def test_unsupported_extension(tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("x")
    with pytest.raises(UnsupportedFormatError):
        read_tags(f)
    assert {".flac", ".mp3"} <= SUPPORTED_EXTENSIONS


def test_verification_failure_aborts_replace(audio: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = audio.read_bytes()
    from overture.tagio import registry

    handler = registry.get_handler(audio)
    monkeypatch.setattr(handler, "_apply", lambda *a, **k: None)  # "writes" nothing
    with pytest.raises(TagWriteError):
        write(audio, title="x")
    assert audio.read_bytes() == before


def test_audio_info_for_every_format(audio: Path) -> None:
    from overture.tagio.registry import audio_info

    write(audio, title="T")
    info = audio_info(audio)
    assert info["size"] == audio.stat().st_size
    assert info["kind"]
    assert info["tag_formats"], "the tag format the file carries is named"
