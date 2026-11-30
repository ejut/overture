"""The demo's made-up music: every artist, album and song here is fictional.

Each album is described twice over. `Album` is the clean version that the demo's stand-in for
MusicBrainz knows; `flaws` say how the copy in the demo library differs from it, so the audit, the
Matches page and the match dialog have something real to show.
"""

import uuid
from dataclasses import dataclass, field

NAMESPACE = uuid.UUID("6f1d3c2e-8f7a-4b8e-9d0c-2a5e4b7c9d10")

# What can be wrong with an album's copy in the demo library.
LOWERCASE_TITLES = "lowercase_titles"  # every title in lower case; a match fixes them
ARTIST_TYPO = "artist_typo"  # one song spells the artist differently (audit: artist names)
NO_GENRE = "no_genre"  # audit: missing genre
NO_COVER = "no_cover"  # no embedded cover (audit: missing cover art; the cover search fills it)
NO_TRACK_NUMBERS = "no_track_numbers"  # audit: missing track number; a match fills them in
STRAY_SPACES = "stray_spaces"  # audit: stray whitespace
YEAR_ONLY = "year_only"  # only the year; a match brings the full release date
MALFORMED_DATE = "malformed_date"  # audit: malformed date


@dataclass(frozen=True)
class Album:
    artist: str
    title: str
    date: str  # the release date as MusicBrainz would have it
    country: str
    genre: str
    tracks: tuple[str, ...]
    lengths: tuple[int, ...]  # seconds, one per track
    flaws: tuple[str, ...] = ()
    known: bool = True  # whether the stand-in MusicBrainz has it (else: "No match")
    discs: int = 1  # split over this many folders, "Title [Disc n]"
    extra_editions: tuple[str, ...] = field(default=("Deluxe Edition",))

    @property
    def release_id(self) -> str:
        return str(uuid.uuid5(NAMESPACE, f"release:{self.artist}:{self.title}"))

    def edition_id(self, name: str) -> str:
        return str(uuid.uuid5(NAMESPACE, f"release:{self.artist}:{self.title}:{name}"))

    def recording_id(self, n: int) -> str:
        return str(uuid.uuid5(NAMESPACE, f"recording:{self.artist}:{self.title}:{n}"))

    @property
    def year(self) -> str:
        return self.date[:4]


def _lengths(*minutes: str) -> tuple[int, ...]:
    out = []
    for m in minutes:
        mm, ss = m.split(":")
        out.append(int(mm) * 60 + int(ss))
    return tuple(out)


ALBUMS: tuple[Album, ...] = (
    Album(
        "The Velvet Pines",
        "Northern Lights Hotel",
        "2014-03-21",
        "SE",
        "Indie",
        (
            "Lobby at Dawn",
            "Room 214",
            "Northern Lights Hotel",
            "Paper Moon Elevator",
            "Checkout Time",
            "Frost on the Window",
            "Last Train North",
        ),
        _lengths("3:12", "4:05", "4:41", "3:37", "2:58", "5:20", "6:02"),
        flaws=(LOWERCASE_TITLES, ARTIST_TYPO),
    ),
    Album(
        "Mira Solberg",
        "Paper Boats",
        "2019-09-06",
        "NO",
        "Folk",
        ("Paper Boats", "Saltwater", "The Lighthouse Keeper", "Kites", "Harbour Song", "Home"),
        _lengths("3:44", "4:10", "5:02", "3:15", "4:28", "3:51"),
        flaws=(NO_COVER, YEAR_ONLY),
    ),
    Album(
        "Static Harbor",
        "Signal / Noise",
        "2008-05-12",
        "GB",
        "Electronic",
        ("Carrier Wave", "Signal", "Noise", "Interference", "Dead Air", "Broadcast", "Sign Off"),
        _lengths("5:31", "6:12", "4:48", "7:03", "3:22", "5:55", "8:10"),
        flaws=(NO_GENRE, NO_TRACK_NUMBERS),
    ),
    Album(
        "Lumen Quartet",
        "Blue Hour Sessions",
        "1962-11-02",
        "US",
        "Jazz",
        ("Blue Hour", "Lanterns", "Night Walk", "Cobalt", "Slow Rain"),
        _lengths("7:41", "6:15", "9:02", "5:48", "8:33"),
        flaws=(YEAR_ONLY,),
    ),
    Album(
        "Kasper Lind",
        "Fjällvägen",
        "2021-01-15",
        "SE",
        "Ambient",
        ("Fjällvägen", "Snöljus", "Tystnad", "Norrsken", "Vinterdvala", "Tö"),
        _lengths("6:20", "7:45", "5:10", "8:02", "9:30", "4:44"),
        flaws=(STRAY_SPACES,),
    ),
    Album(
        "Neon Orchard",
        "Midnight Arcade",
        "1986-07-14",
        "GB",
        "Synthpop",
        (
            "Insert Coin",
            "Midnight Arcade",
            "High Score",
            "Laser Love",
            "Pixel Heart",
            "Game Over",
            "Continue?",
        ),
        _lengths("3:58", "4:22", "3:40", "4:05", "3:31", "4:50", "2:15"),
        flaws=(NO_COVER, LOWERCASE_TITLES),
    ),
    Album(
        "The Hollow Crowns",
        "Rust & Thunder",
        "1979-04-30",
        "US",
        "Rock",
        ("Rust & Thunder", "Gravel Road", "Iron Bride", "Burn the Map", "Coyote", "Long Way Down"),
        _lengths("4:33", "3:48", "5:12", "4:01", "6:45", "7:20"),
        flaws=(MALFORMED_DATE,),
    ),
    Album(
        "Ada Wren",
        "Glass Garden",
        "2016-10-28",
        "IE",
        "Pop",
        ("Glass Garden", "Greenhouse", "Petals", "Fragile", "Bloom", "Thorn", "Evergreen"),
        _lengths("3:21", "3:44", "3:02", "4:10", "3:33", "3:58", "4:27"),
        flaws=(ARTIST_TYPO,),
    ),
    Album(
        "Coastline Radio",
        "Live at the Pier",
        "2011-08-19",
        "AU",
        "Indie",
        (
            "Intro",
            "Summer Static",
            "Boardwalk",
            "Tide Tables",
            "Seagulls",
            "Sunburn",
            "Pier Lights",
            "Low Tide Waltz",
            "Encore: Coastline",
        ),
        _lengths("1:12", "4:02", "3:55", "4:40", "3:18", "4:21", "5:05", "3:50", "6:30"),
        discs=2,
    ),
    Album(
        "Orbit Kids",
        "Space Age Lullabies",
        "2003-02-24",
        "DE",
        "Electronic",
        ("Countdown", "Zero Gravity", "Moon Swing", "Satellite Sleep", "Re-entry"),
        _lengths("2:40", "5:15", "4:30", "6:44", "3:05"),
        flaws=(NO_COVER,),
    ),
    Album(
        "Juno Marsh",
        "Low Tide",
        "1995-06-05",
        "GB",
        "Trip hop",
        ("Low Tide", "Driftwood", "Undertow", "Fog Bank", "Shoreline", "Still Water"),
        _lengths("5:05", "4:40", "5:33", "6:10", "4:22", "7:01"),
    ),
    Album(
        "Brass Lantern",
        "Late Night Standards",
        "1958-03-10",
        "US",
        "Jazz",
        ("Lantern Swing", "After Hours", "Smoke Rings", "The Last Set", "Closing Time"),
        _lengths("4:12", "5:40", "6:05", "7:30", "3:55"),
        flaws=(NO_GENRE, YEAR_ONLY),
    ),
    Album(
        "Polar Freight",
        "Heavy Cargo",
        "1991-09-23",
        "FI",
        "Metal",
        ("Icebreaker", "Heavy Cargo", "Permafrost", "Northbound", "Container Ship", "Whiteout"),
        _lengths("5:22", "6:01", "4:48", "5:55", "6:30", "8:12"),
        flaws=(LOWERCASE_TITLES, NO_TRACK_NUMBERS),
    ),
    Album(
        "Echo Valley Choir",
        "Hymns for the Road",
        "2007-12-01",
        "US",
        "Gospel",
        ("Morning Hymn", "Crossroads", "Valley Song", "Lay Down", "Evening Prayer"),
        _lengths("3:45", "4:20", "4:55", "5:10", "3:30"),
    ),
    Album(
        "Tilde & The Commas",
        "Punctuation",
        "2012-04-02",
        "CA",
        "Indie pop",
        ("Semicolon", "Ellipsis...", "Question Mark", "Full Stop"),
        _lengths("3:01", "3:44", "2:58", "4:12"),
        known=False,
    ),
    Album(
        "Moss & Marrow",
        "Undergrowth",
        "2017-05-19",
        "US",
        "Folk",
        ("Undergrowth", "Lichen", "Root Cellar", "Fern", "Mycelium"),
        _lengths("4:01", "3:33", "5:12", "2:59", "6:20"),
        flaws=(NO_COVER,),
        known=False,
    ),
)


def by_release_id() -> dict[str, tuple[Album, str | None]]:
    """Every release the stand-in MusicBrainz knows: id -> (album, edition name or None)."""
    out: dict[str, tuple[Album, str | None]] = {}
    for album in ALBUMS:
        if not album.known:
            continue
        out[album.release_id] = (album, None)
        for edition in album.extra_editions:
            out[album.edition_id(edition)] = (album, edition)
    return out
