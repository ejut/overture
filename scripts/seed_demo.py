"""Create a small tagged demo library for trying the UI: python scripts/seed_demo.py DIR"""

import shutil
import sys
from pathlib import Path

from overture.domain.models import TagPatch
from overture.tagio.registry import write_tags

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
ALBUMS = [
    (
        "Radiohead",
        "OK Computer",
        1997,
        "Alternative",
        [
            "Airbag",
            "Paranoid Android",
            "Subterranean Homesick Alien",
            "Exit Music (For a Film)",
            "Let Down",
        ],
    ),
    ("Björk", "Homogenic", 1997, "Electronic", ["Hunter", "Jóga", "Unravel", "Bachelorette"]),
    (
        "Miles Davis",
        "Kind of Blue",
        1959,
        "Jazz",
        ["So What", "Freddie Freeloader", "Blue in Green", "All Blues", "Flamenco Sketches"],
    ),
]


def main(root: Path) -> None:
    for artist, album, year, genre, titles in ALBUMS:
        for n, title in enumerate(titles, 1):
            ext = "flac" if n % 2 else "mp3"  # a mix of both formats
            path = root / artist / album / f"{n:02d} {title}.{ext}"
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(FIXTURES / f"silent.{ext}", path)
            tags = {
                "title": title,
                "artists": [artist],
                "album": album,
                "album_artists": [artist],
                "track_number": n,
                "track_total": len(titles),
                "date": str(year),
                "genres": [genre],
            }
            write_tags(path, TagPatch(path=path, set=tags))
    print(f"created {sum(len(a[4]) for a in ALBUMS)} tracks in {root}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
