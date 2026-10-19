# Overture

A web app for organizing and editing the metadata of a self-hosted music library. It runs next to
[Navidrome](https://www.navidrome.org/) (or any server that reads tags from files): Overture edits
the tags in the files, then asks Navidrome to rescan. It never touches Navidrome's database.

Built for big libraries: a 50 000-track library scans in about 5 s, rescans in half a second, and
any page of any sort order loads in a few milliseconds.

![The track list with several tracks selected and the edit panel](docs/img/tracks.png)

## What it does

- **Browse and search** the whole library: virtualized table, sortable columns, accent-insensitive
  prefix search with qualifiers (`artist:`, `year:1990..1999`, `genre:`, `has:cover`, `missing:genre`...),
  albums view with covers.
- **Edit safely.** Every edit (by hand, batch tool, audit fix or MusicBrainz match) is staged as a
  *changeset*: review a before/after diff, apply it in the background, undo it later. Files that
  changed behind Overture's back are reported as conflicts, never overwritten. Writes are atomic
  and verified; optional pre-write backups.
- **Formats:** FLAC, MP3/MP2, Ogg Vorbis, Opus, M4A/M4B (AAC, ALAC), WAV, AIFF, WavPack, True Audio, DSF/DSDIFF,
  WMA, and Monkey's Audio / Musepack (untested). Covers included. See [tag schema](docs/tag-schema.md).
- **Audit** the library: missing tags, inconsistent artist spellings, albums whose tracks disagree,
  track-number gaps, duplicates, malformed dates, covers. Most findings come with a staged fix.
- **Batch tools:** find and replace (regex), renumber, tags from file names, change case, and
  renaming/moving files from tags with a template.
- **MusicBrainz matching** for an album: candidates scored by how well their tracks match yours,
  then stage the ids, titles, dates, numbers... you choose. A background job can also find confident
  matches for albums that have no release id yet, for you to accept in bulk.
- **Stays in sync:** a filesystem watcher keeps the index current when other tools change files;
  moved and renamed files keep their identity (and any staged edits).
- **Accounts:** local users with admin and viewer roles, first-run setup code, CSRF and brute-force
  protection.

Every edit, whatever its source, is reviewed as a changeset before anything is written, and the audit turns
library problems into one-click staged fixes:

![A staged changeset showing old and new values per file](docs/img/changeset.png)

![The audit: inconsistent artist names with a suggested fix](docs/img/audit.png)

## Install

### Docker

```sh
cp .env.example .env        # set OVERTURE_ADMIN_USER / OVERTURE_ADMIN_PASSWORD, at least
docker compose up -d --build
```

Edit `docker-compose.yml` so `/music` is the same directory Navidrome serves, with write access for
Overture (`user:` should match the owner of the files). Open <http://localhost:8000/>.
Put it behind a reverse proxy with HTTPS if it is reachable beyond your LAN.

### From source

```sh
pyenv install -s                       # reads .python-version
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
uvicorn overture.main:app              # UI at http://localhost:8000/
```

To just look around first: `scripts/demo.sh` serves a throwaway demo library
(sign in as `demo` / `demo-password`); see [docs/trying-the-ui.md](docs/trying-the-ui.md).

**Try it on a copy of your music first.** Applying a changeset rewrites tags in the files.

## Configuration

All settings are environment variables prefixed `OVERTURE_` (or in `.env`); the full list with
defaults is in [`src/overture/config.py`](src/overture/config.py) and [`.env.example`](.env.example).

| Variable | Default | Meaning |
|---|---|---|
| `LIBRARY_ROOTS` | `/music` | Comma-separated music directories |
| `DATA_DIR` | `data` | Database, artwork and thumbnail cache |
| `READ_ONLY` | `false` | Refuse every write |
| `ADMIN_USER` / `ADMIN_PASSWORD` | unset | Create this administrator on first start (otherwise the server log prints a one-time setup code) |
| `AUTH_ENABLED` | `true` | Turn off only behind a proxy that authenticates |
| `BACKUP_DIR` / `BACKUP_KEEP_DAYS` | unset / `30` | Keep a copy of each file before it is rewritten |
| `NAVIDROME_URL`, `_USER`, `_PASSWORD` | unset | Ask Navidrome to rescan after writes |
| `MUSICBRAINZ_USER_AGENT` | `Overture/0.1` | Must contain contact details before matching works |
| `WATCH_ENABLED`, `WATCH_FORCE_POLLING` | `true`, `false` | Filesystem watcher; use polling on NFS/SMB |
| `SCAN_ON_STARTUP`, `FULL_SCAN_INTERVAL_MINUTES` | `true`, `0` | Catch-up scan, periodic safety-net scan |

## Command line

```sh
overture serve --port 8000          # run the web server (or: uvicorn overture.main:app)
overture scan [--full]              # index the library (--full re-reads every file)
overture user add NAME --admin      # also: list, passwd, delete (works while the server is down)
overture backup list|restore|prune  # pre-write backups
```

## Development

```sh
ruff check src tests scripts && ruff format --check src tests scripts
mypy src
pytest                    # pytest -m perf -s for the large-library benchmark
npx prettier --check "web/**/*.{js,mjs,json}"   # JS formatting (.prettierrc.json)
node --test web/test      # UI logic tests (no npm install needed)
(cd web/e2e && npm install) && node web/e2e/run.mjs   # drives the UI in Chrome (set CHROME_PATH)
```

Formatting: 4 spaces. JavaScript and JSON are 200 columns, Python is 100. Python follows ruff (`pyproject.toml`, import sorting, `ruff check --fix`);
JS and JSON follow prettier (`.prettierrc.json`). Both tools read those files, so an editor that formats
on save picks the same rules up, provided it does not pass its own width (see `.editorconfig`).

Schema changes need an Alembic migration (`alembic revision --autogenerate -m "..."`); see the notes in
[docs/architecture.md](docs/architecture.md), which also covers every module, the security model and
the design decisions. Other docs: [deploying](docs/deploying.md), [HTTP API](docs/api.md), [tag schema](docs/tag-schema.md), [Navidrome setup](docs/navidrome-setup.md).

## Status

Early software written for one self-hosted library. Not built yet: AcoustID
fingerprinting, Discogs, Speex, two-factor login, single sign-on.
