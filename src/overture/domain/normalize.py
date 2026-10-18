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


def effective_album_artist(tags: TrackTags) -> str:
    """Album artist, falling back to the first track artist."""
    for names in (tags.album_artists, tags.artists):
        if names:
            return names[0]
    return ""


def artist_key(tags: TrackTags) -> str:
    return normalize_key(effective_album_artist(tags))


def album_key(tags: TrackTags, folder: str) -> str:
    """Identity of the album a track belongs to.

    Prefers the MusicBrainz release id. Otherwise album artist + album title, so multi-disc
    albums split across folders merge and same-titled albums by different artists don't.
    Untitled albums are grouped by folder.
    """
    if tags.musicbrainz_albumid:
        return f"mb:{tags.musicbrainz_albumid}"
    title = normalize_key(tags.album or "")
    if not title:
        return f"folder:{folder}"
    return f"{artist_key(tags)}|{title}"
