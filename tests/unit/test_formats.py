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
    assert {
        ".flac",
        ".mp3",
        ".mp2",
        ".ogg",
        ".oga",
        ".opus",
        ".m4a",
        ".m4b",
        ".m4p",
        ".wav",
        ".aif",
        ".aiff",
        ".wv",
        ".ape",
        ".mpc",
        ".tta",
        ".dsf",
        ".dff",
        ".wma",
    } <= SUPPORTED_EXTENSIONS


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
    for ext in (
        "flac",
        "mp3",
        "mp2",
        "ogg",
        "opus",
        "m4a",
        "m4b",
        "wav",
        "aif",
        "wv",
        "tta",
        "dsf",
        "dff",
        "wma",
    ):
        lib.add(f"A/song.{ext}", title=ext, artists=["X"], album="LP", track_number=1)
    engine = make_engine(Settings(data_dir=tmp_path / "data"))
    init_db(engine)
    result = scan(engine, [lib.root])
    assert (result.added, result.errors) == (14, [])


def test_wavpack_apev2_layout(wv_file: Path) -> None:
    from mutagen.wavpack import WavPack

    mbid = "9f1c2a3e-1111-4222-8333-444455556666"
    write_tags(
        wv_file,
        TagPatch(
            path=wv_file,
            set={
                "title": "T",
                "artists": ["A", "B"],
                "date": "1999",
                "track_number": 3,
                "track_total": 12,
                "musicbrainz_recordingid": mbid,
                "compilation": True,
            },
        ),
    )
    raw = WavPack(wv_file).tags
    assert str(raw["Artist"].value) == "A\x00B" and str(raw["Track"].value) == "3/12"
    assert str(raw["Year"].value) == "1999" and str(raw["MUSICBRAINZ_TRACKID"].value) == mbid
    assert str(raw["Compilation"].value) == "1"
    # legacy spellings are read, and removed when the field is written
    audio = WavPack(wv_file)
    audio.tags["ALBUMARTIST"] = "Legacy"
    audio.tags["Date"] = "2001"
    audio.save()
    tags = read_tags(wv_file)
    assert tags.album_artists == ["Legacy"] and tags.date == "1999"  # Year wins over Date
    write_tags(wv_file, TagPatch(path=wv_file, set={"album_artists": ["New"], "date": "2002"}))
    keys = {k.lower() for k in WavPack(wv_file).tags.keys()}
    assert "albumartist" not in keys and "date" not in keys


def test_wma_layout_and_cover_picture(wma_file: Path) -> None:
    from mutagen.asf import ASF

    from tests.unit.test_artwork import image, put

    write_tags(
        wma_file,
        TagPatch(
            path=wma_file,
            set={
                "artists": ["A", "B"],
                "track_number": 3,
                "track_total": 12,
                "disc_number": 1,
                "disc_total": 2,
                "compilation": True,
                "cover": put(image()),
            },
        ),
    )
    raw = ASF(wma_file).tags
    assert [str(v.value) for v in raw["Author"]] == ["A", "B"]
    assert str(raw["WM/TrackNumber"][0].value) == "3" and str(raw["TotalTracks"][0].value) == "12"
    assert str(raw["WM/PartOfSet"][0].value) == "1/2"
    assert raw["WM/IsCompilation"][0].value is True
    assert len(raw["WM/Picture"]) == 1
    tags = read_tags(wma_file)
    assert (tags.track_total, tags.disc_total, tags.compilation) == (12, 2, True) and tags.cover


def test_wma_keeps_other_pictures_when_replacing_the_front_cover(wma_file: Path) -> None:
    from mutagen.asf import ASF
    from mutagen.asf._attrs import ASFByteArrayAttribute

    from overture.tagio.asf import _encode_picture
    from tests.unit.test_artwork import image, put

    audio = ASF(wma_file)
    back = ASFByteArrayAttribute(
        _encode_picture(image("green"), "image/jpeg").replace(b"\x03", b"\x04", 1)
    )
    audio.tags["WM/Picture"] = [back]  # a back cover (type 4) only
    audio.save()
    assert read_tags(wma_file).cover is not None  # falls back to the first picture
    write_tags(wma_file, TagPatch(path=wma_file, set={"cover": put(image("blue"))}))
    assert len(ASF(wma_file).tags["WM/Picture"]) == 1  # the fallback picture counted as the cover


def test_dsf_and_tta_carry_id3(dsf_file: Path, tta_file: Path) -> None:
    from mutagen.dsf import DSF
    from mutagen.trueaudio import TrueAudio

    for path, cls in ((dsf_file, DSF), (tta_file, TrueAudio)):
        write_tags(
            path, TagPatch(path=path, set={"title": "Dì", "genres": ["x", "y"], "track_number": 2})
        )
        assert [str(t) for t in cls(path).tags["TIT2"].text] == ["Dì"]
        assert read_tags(path).genres == ["x", "y"]


def test_apev2_and_asf_reject_a_total_without_a_number(wv_file: Path, wma_file: Path) -> None:
    for path in (wv_file, wma_file):
        before = path.read_bytes()
        with pytest.raises(TagWriteError, match="without"):
            write_tags(path, TagPatch(path=path, set={"track_total": 9}))
        assert path.read_bytes() == before
