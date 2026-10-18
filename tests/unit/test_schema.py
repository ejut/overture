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
