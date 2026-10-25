"""Convert the ID3 tags of MP3 files between versions 2.3 and 2.4."""

from overture.domain.schema import ID3_VERSIONS
from overture.ops import OpError, OpResult, OpTrack, patch


def id3_convert(tracks: list[OpTrack], *, version: str = "2.4") -> OpResult:
    """Rewrite every ID3 tag that is not at `version` in that version.

    Files without an ID3 tag (other formats, or no tag yet) are left alone. Going to 2.3 keeps
    only the year and, when the file has it, the day and month; several artists or genres are
    joined with "/". Going back to 2.4 does not split them again.
    """
    if version not in ID3_VERSIONS:
        raise OpError("version must be 2.3 or 2.4")
    result = OpResult()
    for t in tracks:
        current = t.tags.get("id3_version")
        if current and current != version:
            result.patches.append(patch(t, {"id3_version": version}))
    return result
