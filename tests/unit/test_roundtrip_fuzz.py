"""Randomized round trips: whatever text a user types must come back unchanged from every format."""

import random
import unicodedata
from pathlib import Path

import pytest

from overture.domain.models import TagPatch
from overture.tagio.registry import read_tags, write_tags

ALPHABET = (
    list("abcXYZ019 .,;:'\"()[]{}<>!?@#$%^&*-_=+/\\|~`")
    + list("éüñøçßÅÆŁ")  # Latin
    + list("日本語한국어中文")  # CJK
    + list("Привет Ελληνικά עברית العربية")  # Cyrillic, Greek, RTL
    + ["😀", "🎵", "́", "‍", "ﬃ", " ", "\t"]  # emoji, combining, ZWJ, ligature, NBSP, tab
)


def random_text(rng: random.Random, longest: int = 60) -> str:
    while True:
        text = "".join(rng.choice(ALPHABET) for _ in range(rng.randint(1, longest)))
        text = unicodedata.normalize("NFC", text).strip()
        if text:
            return text


@pytest.fixture(
    params=["flac_file", "mp3_file", "ogg_file", "opus_file", "m4a_file", "wav_file", "aiff_file"]
)
def audio(request: pytest.FixtureRequest) -> Path:
    return Path(request.getfixturevalue(request.param))


@pytest.mark.parametrize("seed", range(6))
def test_random_text_survives_every_format(audio: Path, seed: int) -> None:
    rng = random.Random(seed)
    values = {
        "title": random_text(rng),
        "album": random_text(rng),
        "comment": random_text(rng, 200),
        "artists": [random_text(rng, 25) for _ in range(rng.randint(1, 3))],
        "album_artists": [random_text(rng, 25)],
        "genres": [random_text(rng, 15) for _ in range(rng.randint(1, 2))],
        "composers": [random_text(rng, 25)],
    }
    # ID3v2.4 and the other formats keep multiple values distinct; strings with the list
    # separators of the formats would not survive, and the schema says so by splitting there.
    write_tags(audio, TagPatch(path=audio, set=values))
    tags = read_tags(audio)
    for field, expected in values.items():
        actual = getattr(tags, field)
        normalized = (
            [unicodedata.normalize("NFC", v).strip() for v in expected]
            if isinstance(expected, list)
            else expected.strip()
        )
        assert actual == normalized, (
            f"{audio.suffix} {field}: wrote {normalized!r}, read {actual!r}"
        )


def test_very_long_and_awkward_values(audio: Path) -> None:
    long_title = "A" * 3000
    write_tags(
        audio, TagPatch(path=audio, set={"title": long_title, "comment": "line one\nline two"})
    )
    tags = read_tags(audio)
    assert tags.title == long_title and tags.comment == "line one\nline two"
