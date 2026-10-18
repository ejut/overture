"""FTS5 virtual table over the tracks index, kept in sync by triggers."""

import re

_COLS = "title, artist, album, album_artist, path"
_NEW = "new.title, new.artist, new.album, new.album_artist, new.path"
_OLD = "old.title, old.artist, old.album, old.album_artist, old.path"

FTS_DDL = [
    f"""CREATE VIRTUAL TABLE IF NOT EXISTS tracks_fts USING fts5(
        {_COLS}, content='tracks', content_rowid='id', tokenize='unicode61 remove_diacritics 2')""",
    f"""CREATE TRIGGER IF NOT EXISTS tracks_ai AFTER INSERT ON tracks BEGIN
        INSERT INTO tracks_fts(rowid, {_COLS}) VALUES (new.id, {_NEW}); END""",
    f"""CREATE TRIGGER IF NOT EXISTS tracks_ad AFTER DELETE ON tracks BEGIN
        INSERT INTO tracks_fts(tracks_fts, rowid, {_COLS})
        VALUES ('delete', old.id, {_OLD}); END""",
    f"""CREATE TRIGGER IF NOT EXISTS tracks_au AFTER UPDATE ON tracks BEGIN
        INSERT INTO tracks_fts(tracks_fts, rowid, {_COLS})
        VALUES ('delete', old.id, {_OLD});
        INSERT INTO tracks_fts(rowid, {_COLS}) VALUES (new.id, {_NEW}); END""",
]

_TOKEN = re.compile(r"\w+")


def match_expression(query: str) -> str | None:
    """Turn free user text into a safe FTS5 query: every word is a quoted prefix term (AND)."""
    tokens = _TOKEN.findall(query)
    return " ".join(f'"{t}"*' for t in tokens) or None
