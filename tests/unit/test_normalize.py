from overture.domain.models import TrackTags
from overture.domain.normalize import album_key, artist_key, normalize_key


def test_normalize_key() -> None:
    assert normalize_key("  Café  AC/DC! ") == "cafe ac dc"
    assert normalize_key("愛 Love") == "愛 love"
    assert normalize_key("") == ""


def test_album_key_merges_multidisc_and_separates_artists() -> None:
    a = TrackTags(album="Greatest Hits", album_artists=["Queen"])
    b = TrackTags(album="greatest hits", artists=["QUEEN"])
    c = TrackTags(album="Greatest Hits", album_artists=["ABBA"])
    assert album_key(a, "/m/CD1") == album_key(b, "/m/CD2")
    assert album_key(a, "/m/x") != album_key(c, "/m/x")


def test_album_key_prefers_musicbrainz_and_falls_back_to_folder() -> None:
    mb = TrackTags(album="A", musicbrainz_albumid="0a0a0a0a-2222-4333-8444-555566667777")
    assert album_key(mb, "/m/x").startswith("mb:")
    assert album_key(TrackTags(), "/m/loose") == "folder:/m/loose"


def test_artist_key_falls_back_to_track_artist() -> None:
    assert artist_key(TrackTags(artists=["Björk"])) == "bjork"
    assert artist_key(TrackTags()) == ""


def test_compilation_without_album_artist_groups_under_various_artists() -> None:
    from overture.domain.models import TrackTags
    from overture.domain.normalize import album_key, effective_album_artist

    comp = TrackTags(artists=["Solo A"], album="Hits", compilation=True)
    other = TrackTags(artists=["Solo B"], album="Hits", compilation=True)
    assert effective_album_artist(comp) == "Various Artists"
    assert album_key(comp, "/m/a") == album_key(
        other, "/m/b"
    )  # one album despite different artists
    plain = TrackTags(artists=["Solo A"], album="Hits")
    assert effective_album_artist(plain) == "Solo A"
    explicit = TrackTags(
        artists=["Solo A"], album_artists=["Curator"], album="Hits", compilation=True
    )
    assert effective_album_artist(explicit) == "Curator"
