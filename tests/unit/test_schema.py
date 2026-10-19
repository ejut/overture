import pytest

from overture.domain.models import TagPatch
from overture.domain.schema import PatchError, coerce_patch


def patch(**kw):
    return TagPatch(path="x.flac", **kw)


def test_normalizes_values() -> None:
    changes = coerce_patch(
        patch(set={"title": "  Hi  ", "artists": "Solo", "track_number": "03", "date": "2020-05"})
    )
    assert changes == {"title": "Hi", "artists": ["Solo"], "track_number": 3, "date": "2020-05"}


def test_blank_values_and_clear_mean_remove() -> None:
    changes = coerce_patch(patch(set={"title": " ", "genres": ["", " "]}, clear=["album"]))
    assert changes == {"title": None, "genres": None, "album": None}


@pytest.mark.parametrize(
    "bad",
    [
        {"nope": "x"},
        {"date": "May 2020"},
        {"track_number": "abc"},
        {"track_number": -1},
        {"musicbrainz_albumid": "not-a-uuid"},
        {"artists": [1]},
    ],
)
def test_rejects_invalid(bad) -> None:
    with pytest.raises(PatchError):
        coerce_patch(patch(set=bad))


def test_set_and_clear_conflict() -> None:
    with pytest.raises(PatchError):
        coerce_patch(patch(set={"title": "a"}, clear=["title"]))


def test_compilation_accepts_yes_no_spellings() -> None:
    from pathlib import Path

    from overture.domain.models import TagPatch
    from overture.domain.schema import PatchError, coerce_patch

    def coerce(value: object) -> object:
        return coerce_patch(TagPatch(path=Path("x"), set={"compilation": value}))["compilation"]

    assert [coerce(v) for v in (True, 1, "1", "Yes", " TRUE ")] == [True] * 5
    assert [coerce(v) for v in (False, 0, "0", "no", "", None)] == [None] * 6  # "no" means absent
    for bad in ("maybe", [], 2.5):
        with __import__("pytest").raises(PatchError):
            coerce(bad)
