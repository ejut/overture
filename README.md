# Overture

Web-based metadata organizer and editor for self-hosted music libraries. Built to sit
alongside Navidrome: it edits tags in the files, then asks Navidrome to rescan.

## Principles

- Files are the source of truth; the SQLite index is rebuildable.
- Edits are staged as changesets: preview, apply, undo.
- Writes are atomic and journaled.
- Designed for 10k+ track libraries: incremental scans, keyset pagination, background jobs.

## Development

```sh
pyenv install -s   # reads .python-version (3.14.8)
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
overture scan                          # index OVERTURE_LIBRARY_ROOTS (incremental)
uvicorn overture.main:app --reload     # API: /api/tracks, /api/albums, /api/search
pytest                                 # pytest -m perf -s for the large-library benchmark
```

See `docs/architecture.md` for the module breakdown.
