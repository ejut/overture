# Overture

Web-based metadata organizer and editor for self-hosted music libraries. Built to sit
alongside Navidrome: it edits tags in the files, then asks Navidrome to rescan.

## Principles

- Files are the source of truth; the SQLite index is rebuildable.
- Edits are staged as changesets: preview, apply, undo.
- Writes are atomic; each changeset item keeps its pre-image so it can be undone.
- Designed for 10k+ track libraries: incremental scans, keyset pagination, background jobs.

## Development

```sh
pyenv install -s   # reads .python-version (3.14.8)
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
overture scan                          # index OVERTURE_LIBRARY_ROOTS (incremental)
uvicorn overture.main:app --reload     # UI at http://localhost:8000/, API under /api
pytest                                 # pytest -m perf -s for the large-library benchmark
node --test web/test                   # UI logic tests (no npm install needed)
```

See `docs/architecture.md` for the module breakdown.
