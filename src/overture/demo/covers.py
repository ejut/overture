"""Made-up album covers for the demo, drawn from the album's name so each album always gets the
same picture. `variant` gives the cover search a few different-looking versions to choose from."""

import hashlib
import io
import unicodedata

from PIL import Image, ImageDraw, ImageFont


def _palette(seed: bytes) -> list[tuple[int, int, int]]:
    def colour(i: int) -> tuple[int, int, int]:
        r, g, b = seed[i], seed[i + 1], seed[i + 2]
        return (60 + r % 180, 40 + g % 190, 50 + b % 180)

    return [colour(0), colour(3), colour(6), colour(9)]


def _plain(text: str) -> str:
    """Without accents: Pillow's built-in font has no glyphs for å, ä or ö."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def cover(artist: str, title: str, *, variant: int = 0, size: int = 600) -> bytes:
    """A JPEG cover: a two-colour gradient, a few shapes, and the title and artist."""
    seed = hashlib.sha256(f"{artist}\0{title}".encode()).digest()
    top, bottom, accent, _ = _palette(seed)
    if variant:  # the same design, recoloured
        top, bottom = bottom, top
        accent = tuple(255 - c for c in accent)  # type: ignore[assignment]
    img = Image.new("RGB", (size, size))
    draw = ImageDraw.Draw(img)
    for y in range(size):
        t = y / (size - 1)
        draw.line(
            [(0, y), (size, y)],
            fill=tuple(round(a + (b - a) * t) for a, b in zip(top, bottom, strict=True)),
        )
    shape = seed[12] % 3
    for i in range(3 + seed[13] % 4):
        cx, cy = seed[14 + i] / 255 * size, seed[20 + i] / 255 * size
        r = size * (0.08 + seed[26 + i] / 255 * 0.22)
        box = [cx - r, cy - r, cx + r, cy + r]
        if shape == 0:
            draw.ellipse(box, outline=accent, width=max(2, size // 90))
        elif shape == 1:
            draw.rectangle(box, outline=accent, width=max(2, size // 90))
        else:
            draw.line([(0, cy), (size, cy + r)], fill=accent, width=max(3, size // 60))
    font_big = ImageFont.load_default(size=size // 12)
    font_small = ImageFont.load_default(size=size // 22)
    margin = size // 14
    draw.text((margin, size - margin * 3.2), _plain(title), font=font_big, fill=(250, 248, 240))
    draw.text(
        (margin, size - margin * 1.6), _plain(artist).upper(), font=font_small, fill=(235, 232, 225)
    )
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    return out.getvalue()
