"""Artist/album key derivation and text cleanup."""

import re
import unicodedata

from overture.domain.models import TrackTags

_NON_WORD = re.compile(r"[\W_]+")


def normalize_key(text: str) -> str:
    """Case-, accent- and punctuation-insensitive form of `text` ("Café  AC/DC" -> "cafe ac dc")."""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return _NON_WORD.sub(" ", stripped.casefold()).strip()


VARIOUS_ARTISTS = "Various Artists"


def effective_album_artist(tags: TrackTags) -> str:
    """Album artist; for a compilation without one, "Various Artists"; else the first artist."""
    if tags.album_artists:
        return tags.album_artists[0]
    if tags.compilation:
        return VARIOUS_ARTISTS
    return tags.artists[0] if tags.artists else ""


def artist_key(tags: TrackTags) -> str:
    return normalize_key(effective_album_artist(tags))


def album_key(tags: TrackTags, folder: str) -> str:
    """Identity of the album a track belongs to.

    Main artist (album artist, else the first track artist) plus album title, so multi-disc
    albums split across folders merge and same-titled albums by different artists don't.
    Untitled albums are grouped by folder. The MusicBrainz release id is deliberately not part
    of it: grouping follows the tags a person can see and edit, and a stray or missing id on
    some tracks must not split an album.
    """
    title = normalize_key(tags.album or "")
    if not title:
        return f"folder:{folder}"
    return f"{artist_key(tags)}|{title}"
