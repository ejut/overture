import io
from pathlib import Path

import pytest
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3
from PIL import Image

from overture.artwork import thumbs
from overture.artwork.store import ArtworkError, get_store, inspect, sha1
from overture.domain.models import TagPatch
from overture.domain.schema import PatchError, coerce_patch
from overture.tagio.registry import read_tags, write_tags


def image(color: str = "red", fmt: str = "JPEG", size: tuple[int, int] = (40, 30)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, fmt)
    return out.getvalue()


def put(data: bytes) -> str:
    return get_store().put_validated(data).sha


@pytest.fixture(
    params=["flac_file", "mp3_file", "ogg_file", "opus_file", "m4a_file", "wav_file", "aiff_file"]
)
def audio(request: pytest.FixtureRequest) -> Path:
    return Path(request.getfixturevalue(request.param))


def test_embed_read_replace_and_clear_cover(audio: Path) -> None:
    assert read_tags(audio).cover is None
    red, blue = image("red"), image("blue", "PNG")
    write_tags(audio, TagPatch(path=audio, set={"cover": put(red)}))
    assert read_tags(audio).cover == sha1(red)
    write_tags(audio, TagPatch(path=audio, set={"cover": put(blue)}))
    assert read_tags(audio).cover == sha1(blue)
    from overture.tagio.registry import get_handler

    data, mime = get_handler(audio).read_cover(audio)  # type: ignore[misc]
    assert data == blue and mime == "image/png"
    write_tags(audio, TagPatch(path=audio, clear=["cover"]))
    assert read_tags(audio).cover is None
    assert get_handler(audio).read_cover(audio) is None


def test_other_tags_survive_cover_edits_and_vice_versa(audio: Path) -> None:
    write_tags(audio, TagPatch(path=audio, set={"title": "T", "artists": ["A"]}))
    write_tags(audio, TagPatch(path=audio, set={"cover": put(image())}))
    write_tags(audio, TagPatch(path=audio, set={"album": "LP"}))
    tags = read_tags(audio)
    assert (tags.title, tags.artists, tags.album) == ("T", ["A"], "LP") and tags.cover


def test_replacing_a_cover_keeps_the_old_image_for_undo(audio: Path) -> None:
    red, blue = image("red"), image("blue")
    write_tags(audio, TagPatch(path=audio, set={"cover": put(red)}))
    get_store().root.joinpath(sha1(red)[:2], sha1(red)).unlink()  # pretend it was never stored
    write_tags(audio, TagPatch(path=audio, set={"cover": put(blue)}))
    assert get_store().get(sha1(red)) == red  # saved from the file before it was replaced
    write_tags(audio, TagPatch(path=audio, set={"cover": sha1(red)}))
    assert read_tags(audio).cover == sha1(red)


def test_unknown_cover_id_is_rejected_and_file_untouched(audio: Path) -> None:
    from overture.tagio.base import TagWriteError

    before = audio.read_bytes()
    with pytest.raises(TagWriteError, match="artwork store"):
        write_tags(audio, TagPatch(path=audio, set={"cover": "0" * 40}))
    assert audio.read_bytes() == before


def test_flac_keeps_pictures_that_are_not_the_cover(flac_file: Path) -> None:
    audio = FLAC(flac_file)
    for kind, color in ((3, "red"), (4, "green")):  # front cover + back cover
        pic = Picture()
        pic.type, pic.mime, pic.data = kind, "image/jpeg", image(color)
        pic.width, pic.height = 40, 30
        audio.add_picture(pic)
    audio.save()
    write_tags(flac_file, TagPatch(path=flac_file, set={"cover": put(image("blue"))}))
    kinds = sorted(p.type for p in FLAC(flac_file).pictures)
    assert kinds == [3, 4]
    assert read_tags(flac_file).cover == sha1(image("blue"))


def test_picture_of_another_type_counts_as_the_cover_when_no_front_cover(flac_file: Path) -> None:
    audio = FLAC(flac_file)
    pic = Picture()
    pic.type, pic.mime, pic.data = 0, "image/jpeg", image("green")
    audio.add_picture(pic)
    audio.save()
    assert read_tags(flac_file).cover == sha1(image("green"))


def test_id3_v23_replaces_only_the_front_cover(mp3_file: Path) -> None:
    tags = ID3()
    tags.add(APIC(encoding=1, mime="image/jpeg", type=3, desc="front", data=image("red")))
    tags.add(APIC(encoding=1, mime="image/jpeg", type=4, desc="back", data=image("green")))
    tags.save(mp3_file, v2_version=3)
    write_tags(mp3_file, TagPatch(path=mp3_file, set={"cover": put(image("blue"))}))
    saved = ID3(mp3_file)
    assert sorted(f.type for f in saved.getall("APIC")) == [3, 4]
    assert read_tags(mp3_file).cover == sha1(image("blue"))
    assert saved.version[1] == 3  # a v2.3 file stays v2.3


def test_schema_accepts_only_sha1_cover_ids() -> None:
    sha = "A" * 40
    assert coerce_patch(TagPatch(path=Path("x"), set={"cover": sha}))["cover"] == "a" * 40
    assert coerce_patch(TagPatch(path=Path("x"), clear=["cover"])) == {"cover": None}
    for bad in ("short", "g" * 40, 123):
        with pytest.raises(PatchError):
            coerce_patch(TagPatch(path=Path("x"), set={"cover": bad}))


def test_inspect_rejects_bad_images() -> None:
    assert inspect(image()).mime == "image/jpeg" and inspect(image(fmt="PNG")).mime == "image/png"
    for bad in (b"", b"not an image", image(fmt="GIF"), b"\xff\xd8\xff" + b"x" * 50):
        with pytest.raises(ArtworkError):
            inspect(bad)
    with pytest.raises(ArtworkError, match="larger"):
        inspect(b"x" * (16 * 1024 * 1024 + 1))


def test_thumbnails_fit_and_are_cached() -> None:
    data = image(size=(400, 200))
    sha = sha1(data)
    small = thumbs.thumbnail(sha, data, 128)
    with Image.open(io.BytesIO(small)) as img:
        assert img.size == (128, 64)
    assert thumbs.thumbnail(sha, b"garbage", 128) == small  # served from the cache
    with pytest.raises(ValueError):
        thumbs.thumbnail(sha, data, 100)
    with pytest.raises(ArtworkError):
        thumbs.thumbnail(sha1(b"x"), b"x", 64)


def test_store_is_content_addressed_and_safe_against_bad_ids() -> None:
    store = get_store()
    sha = store.put(b"hello")
    assert sha == sha1(b"hello") and store.get(sha) == b"hello" and store.exists(sha)
    assert store.put(b"hello") == sha
    for bad in ("../../etc/passwd", "", "ZZ" * 20, "a" * 39):
        assert store.get(bad) is None and not store.exists(bad)


def test_normalize_shrinks_converts_and_leaves_good_images_alone() -> None:
    from overture.artwork.store import normalize

    big_png = image(fmt="PNG", size=(2000, 1000))
    small_jpeg = image(size=(100, 50))
    assert (
        normalize(small_jpeg) is small_jpeg
        and normalize(small_jpeg, max_px=500, jpeg=True) is small_jpeg
    )

    shrunk = normalize(big_png, max_px=500)
    info = inspect(shrunk)
    assert (info.mime, info.width, info.height) == ("image/png", 500, 250)

    converted = inspect(normalize(big_png, max_px=1000, jpeg=True))
    assert (converted.mime, converted.width) == ("image/jpeg", 1000)
    assert inspect(normalize(big_png, jpeg=True)).width == 2000  # converted without resizing
    assert len(normalize(big_png, max_px=500, jpeg=True)) < len(big_png)

    out = io.BytesIO()
    Image.new("RGBA", (40, 40), (255, 0, 0, 0)).save(out, "PNG")  # fully transparent
    flat = Image.open(io.BytesIO(normalize(out.getvalue(), jpeg=True)))
    assert flat.mode == "RGB" and flat.getpixel((5, 5))[0] > 240  # transparency became white


def test_upload_endpoint_applies_normalization(client) -> None:  # type: ignore[no-untyped-def]
    big = image(fmt="PNG", size=(1600, 800))
    r = client.post(
        "/api/artwork?max_px=800&jpeg=true", content=big, headers={"content-type": "image/png"}
    )
    assert r.status_code == 201
    body = r.json()
    assert (body["mime"], body["width"], body["height"]) == ("image/jpeg", 800, 400)
    assert (
        client.post("/api/artwork?max_px=10", content=big).status_code == 422
    )  # below the minimum
