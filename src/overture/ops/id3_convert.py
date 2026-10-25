"""Convert the ID3 tags of MP3 files between versions 2.3 and 2.4."""

from overture.domain.schema import ID3_VERSIONS
from overture.ops import OpError, OpResult, OpTrack, patch

SPLIT_FIELDS = ("artists", "album_artists", "genres", "composers")


def _split(values: list[str], keep: set[str]) -> list[str]:
    """Each value cut at "/", except the values that are names in themselves (`keep`)."""
    out: list[str] = []
    for value in values:
        parts = [value] if value.casefold() in keep else [p.strip() for p in value.split("/")]
        out += [p for p in parts if p]
    return out


def id3_convert(
    tracks: list[OpTrack],
    *,
    version: str = "2.4",
    split: list[str] | None = None,
    keep: list[str] | None = None,
) -> OpResult:
    """Rewrite every ID3 tag that is not at `version` in that version.

    Files without an ID3 tag (other formats, or no tag yet) are left alone. Going to 2.3 keeps
    only the year and, when the file has it, the day and month; several artists or genres are
    joined with "/". Going back to 2.4 does not split them again, unless `split` names the fields
    to cut at "/" (2.4 only): a "/" can also be part of a name, so `keep` lists the values that
    stay whole, such as AC/DC. Tracks already in 2.4 get the split too.
    """
    if version not in ID3_VERSIONS:
        raise OpError("version must be 2.3 or 2.4")
    fields = [f for f in (split or []) if version == "2.4"]
    unknown = [f for f in fields if f not in SPLIT_FIELDS]
    if unknown:
        raise OpError(f"cannot split: {', '.join(unknown)}")
    whole = {k.strip().casefold() for k in (keep or []) if k.strip()}

    result = OpResult()
    for t in tracks:
        current = t.tags.get("id3_version")
        if not current:
            continue
        values: dict[str, object] = {}
        for field in fields:
            old = t.tags.get(field) or []
            new = _split(old, whole)
            if new != old:
                values[field] = new
        if current != version:
            values["id3_version"] = version
        if values:
            result.patches.append(patch(t, values))
    return result
