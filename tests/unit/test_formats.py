import base64
from pathlib import Path

import pytest
from mutagen.flac import Picture
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis

from overture.domain.models import TagPatch
from overture.tagio.base import TagWriteError
from overture.tagio.registry import SUPPORTED_EXTENSIONS, read_tags, write_tags
from tests.unit.test_artwork import image, put


def test_all_formats_are_registered() -> None:
    assert {".flac", ".mp3", ".ogg", ".oga", ".opus", ".m4a"} <= SUPPORTED_EXTENSIONS


@pytest.mark.parametrize("fixture", ["ogg_file", "opus_file"])
def test_ogg_keeps_other_pictures_and_survives_a_damaged_one(
    fixture: str, request: pytest.FixtureRequest
) -> None:
    path: Path = request.getfixturevalue(fixture)
    audio = (OggVorbis if fixture == "ogg_file" else OggOpus)(path)
    back = Picture()
    back.type, back.mime, back.data = 4, "image/jpeg", image("green")
    audio["METADATA_BLOCK_PICTURE"] = [
        base64.b64encode(back.write()).decode(),
        "!!! not base64 or a picture !!!",
    ]
    audio.save()
    assert read_tags(path).cover is not None  # falls back to the readable back cover
    write_tags(path, TagPatch(path=path, set={"cover": put(image("blue"))}))
    stored = (OggVorbis if fixture == "ogg_file" else OggOpus)(path)["METADATA_BLOCK_PICTURE"]
    assert len(stored) >= 1
    kinds = sorted(Picture(base64.b64decode(v)).type for v in stored if len(v) > 40)
    assert 3 in kinds


def test_opus_and_ogg_share_vorbis_comment_aliases(ogg_file: Path, opus_file: Path) -> None:
    for path, cls in ((ogg_file, OggVorbis), (opus_file, OggOpus)):
        audio = cls(path)
        audio["ALBUM ARTIST"] = ["Legacy Name"]
        audio["YEAR"] = ["1999"]
        audio["TRACKNUMBER"] = ["3/12"]
        audio.save()
        tags = read_tags(path)
        assert (tags.album_artists, tags.date, tags.track_number, tags.track_total) == (
            ["Legacy Name"],
            "1999",
            3,
            12,
        )
        write_tags(path, TagPatch(path=path, set={"album_artists": ["New"], "track_number": 4}))
        raw = cls(path)
        assert "ALBUM ARTIST" not in raw and raw["ALBUMARTIST"] == ["New"]
        assert raw["TRACKNUMBER"] == ["4"] and raw["TRACKTOTAL"] == ["12"]


def test_m4a_stores_numbers_as_pairs_and_ids_as_freeform_atoms(m4a_file: Path) -> None:
    mbid = "9f1c2a3e-1111-4222-8333-444455556666"
    write_tags(
        m4a_file,
        TagPatch(
            path=m4a_file,
            set={
                "track_number": 3,
                "track_total": 12,
                "disc_number": 1,
                "musicbrainz_recordingid": mbid,
                "genres": ["A", "B"],
                "artists": ["X", "Y"],
            },
        ),
    )
    raw = MP4(m4a_file).tags
    assert raw["trkn"] == [(3, 12)] and raw["disk"] == [(1, 0)]
    assert bytes(raw["----:com.apple.iTunes:MusicBrainz Track Id"][0]).decode() == mbid
    assert raw["\xa9gen"] == ["A", "B"] and raw["\xa9ART"] == ["X", "Y"]
    tags = read_tags(m4a_file)
    assert (tags.track_number, tags.track_total, tags.disc_number, tags.disc_total) == (
        3,
        12,
        1,
        None,
    )


def test_m4a_rejects_a_total_without_a_number(m4a_file: Path) -> None:
    before = m4a_file.read_bytes()
    with pytest.raises(TagWriteError, match="without"):
        write_tags(m4a_file, TagPatch(path=m4a_file, set={"track_total": 9}))
    assert m4a_file.read_bytes() == before


def test_scanner_indexes_every_format(tmp_path: Path) -> None:
    from overture.config import Settings
    from overture.db.engine import init_db, make_engine
    from overture.library.scanner import scan
    from tests.conftest import Library

    lib = Library(tmp_path / "music")
    for ext in ("flac", "mp3", "ogg", "opus", "m4a"):
        lib.add(f"A/song.{ext}", title=ext, artists=["X"], album="LP", track_number=1)
    engine = make_engine(Settings(data_dir=tmp_path / "data"))
    init_db(engine)
    result = scan(engine, [lib.root])
    assert (result.added, result.errors) == (5, [])
