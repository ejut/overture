# Architecture

Module map (see `src/overture/`):

| Package | Responsibility |
|---|---|
| `tagio` | Only code that touches audio files: one handler per format (`BaseHandler` subclasses) |
| `domain` | Canonical tag model, validation, normalization |
| `library` | Scanner, watcher, reconcile, move detection, queries, search language, stats |
| `db` | SQLite (WAL) engine, tables, FTS5, repositories |
| `changes` | Changeset engine: stage, diff, conflict check, apply, undo |
| `ops` | Batch operations that emit patches |
| `providers` | MusicBrainz client, track matcher, bulk suggestions, rate limiting, cache |
| `artwork` | Content-addressed image store, normalization, thumbnails |
| `audit` | Library health checks and fixes |
| `integrations` | Navidrome client |
| `jobs` | Persistent queue, workers, progress |
| `security` | Auth, path sandboxing |
| `api` | Thin REST layer |

Flow: edit / batch rule / enrichment -> TagPatch -> Changeset (staged) -> preview -> apply job
-> atomic tag write (pre-image kept on the item) -> re-index touched paths -> debounced Navidrome rescan (see navidrome-setup.md).

## Library index

- `scan` walks the roots, diffs `(mtime_ns, size)` against the `tracks` table, reads tags only
  for new/changed files (process pool), and upserts in batches. Dot-files are skipped.
- Safety: a scan refuses (changing nothing) if a root is missing or an indexed root now holds
  no audio (unmounted volume); rows under a directory that errored during the walk are never
  deleted; unreadable files are reported, not fatal.
- Search is FTS5 (prefix, accent-insensitive) kept in sync by triggers, with a small query language
  (see below). Lists use keyset
  pagination (`cursor` is opaque). `GET /api/tracks` sorts by `path`, `title`, `artist`, `album`,
  `album_artist` or `track` (`dir=asc|desc`); the cursor carries the sort values plus the row id, so
  ties are exact, and text sorts are case-insensitive and index-backed (migration 0005). A cursor
  only works with the sort that produced it (HTTP 422 otherwise). Album identity (`domain/normalize.py`): main artist (album artist, else the first track artist) + album
  title; a track without a title is grouped by its folder. The MusicBrainz release id is deliberately not part
  of it, so a stray or missing id on some tracks can never split or merge albums.
- Measured on a synthetic library of 50 000 tiny files (`pytest -m perf -s`): first scan 5 s, no-change
  rescan 0.5 s, a page of any sort order 1-4 ms even 500 pages deep, search 7 ms, a full audit 2.3 s.
  Real files with large embedded art will be slower on first scan (I/O bound); rescans stay cheap.

## Changesets

Edits are never written directly. `POST /api/changesets` validates patches against the
index (no file I/O) and stores, per file, only the fields that actually change: the new
values (`patch`) and the old ones (`before`). Items are the undo journal.

- **Review:** `GET /api/changesets/{id}/items` pages through the diff (keyset by item id).
- **Apply:** for each item the file is re-read and compared with `before` on the touched
  fields only. Match: write atomically, re-read, refresh the index row, commit the item.
  Already at the target (crash after write): mark applied. Anything else: `conflict`, file
  untouched. Items commit individually, so apply is resumable and conflicts can be retried.
- **Undo:** the same check in reverse; a file edited since apply is `undo_conflict` and left alone.
- Changeset status is derived from item counts: `staged`, `applied`, `partial`, `undone`.
- `POST .../apply` and `.../undo` validate (read-only, nothing to do) and then queue a job
  (202); applies and undos also run under a process-wide lock.

## Jobs

Long work runs as persistent jobs in the `jobs` table. Kinds: `scan` (optionally `full`), `reconcile`
(watcher), `apply_changeset`, `undo_changeset`, `audit`, `suggest_matches`.

- **Queue:** `queue.enqueue` coalesces an identical queued/running job (same kind and params),
  so clicking "scan" twice yields one scan.
- **Worker:** one thread, started in the app lifespan, runs jobs one at a time in id order.
  Serial execution is intentional: scans, applies and undos share files and the index.
- **Progress:** tasks call `ctx.progress(done, total)`; writes are throttled to ~4/s.
  `GET /api/jobs/{id}` polls, `GET /api/jobs/{id}/events` streams SSE.
- **Cancel:** `POST /api/jobs/{id}/cancel`. Queued jobs cancel immediately; running jobs stop at
  their next progress report. Scans keep what they indexed; applies keep what they wrote
  (resumable, see Changesets).
- **Restart:** jobs left `running` are requeued (tasks are idempotent), and failed after 3 attempts.
- **History:** only the newest 500 finished jobs are kept.
- Endpoints: `POST /api/jobs/scan`, `GET /api/jobs[?active=true]`.

## Schema migrations

Alembic, with scripts inside the package (`src/overture/db/migrations/versions`) so installed
copies and the Docker image carry them. `init_db` runs `upgrade head` at startup.

- Change `db/tables.py`, then `alembic revision --autogenerate -m "..."` and review the script.
  SQLite needs batch mode for most ALTERs, but **a batch operation rebuilds the table and drops the FTS
  triggers attached to `tracks`**: use plain `op.add_column` / `op.create_index` there (new tables are fine).
  Adding a tag field also needs a data migration zeroing `tracks.mtime_ns` (see 0006, 0008) so the next
  scan re-reads every file. The `*_ci` expression indexes are ignored by autogenerate (it cannot reflect them).
- `tests/integration/test_migrations.py` fails if the models and the migrations disagree.
- FTS5 objects are created by hand-written statements in the baseline migration; autogenerate
  ignores `tracks_fts*`. A future FTS change is a new migration, never an edit of 0001.
- A database created by the pre-migration bootstrap is stamped if its schema is current,
  otherwise startup refuses with instructions to delete it (the index rebuilds on scan;
  changesets would be lost, so back up first if they matter).

## Filesystem watcher

Keeps the index current when files change outside Overture (a different tagger, a copy, a
delete). `watchfiles` (inotify / FSEvents) runs in its own thread, debounced; it never writes
the index itself, it queues jobs:

- a few paths: a `reconcile` job (`library/reconcile.py`) stats just those files/folders,
  re-reads what changed, and removes rows for paths that are gone. A folder event walks that folder.
- more than 1000 paths, an event on a library root, or a removal of more than 500 rows:
  a full `scan` instead. The scan owns the "volume not mounted" safeguards, so a single
  alarming event can never wipe the index.
- Hidden files/folders (including our own temp files) and non-audio files are ignored.
  Overture's own writes also raise events; they find the index already current.
- Startup queues a catch-up scan (`OVERTURE_SCAN_ON_STARTUP`). The watcher is skipped, with a
  warning, if a library root is missing.
- Network mounts (NFS/SMB) usually deliver no events: set `OVERTURE_WATCH_FORCE_POLLING=true`
  (stat-polls every `OVERTURE_WATCH_POLL_SECONDS`, costly on big libraries) and/or
  `OVERTURE_FULL_SCAN_INTERVAL_MINUTES` for a periodic safety-net scan.
- Directory symlinks and event loss (inotify queue overflow) are only caught by a full scan.
- On Linux every watched directory costs an inotify watch; a library with many thousands of folders
  can exceed the default `fs.inotify.max_user_watches` (8192 on many distributions). Raise it
  (`sysctl fs.inotify.max_user_watches=524288`) or fall back to polling plus a periodic full scan.

## Move detection

A rename or move used to look like delete + add: the track got a new id and was re-read, and
staged changeset edits pointed at a path that no longer existed. Now `library/moves.py` pairs
vanished rows with new files (in full scans and in watcher `reconcile` jobs) and re-points the
existing row, keeping its id. Staged, applied and conflicted changeset items follow the file
too, so a staged edit survives a rename and an applied changeset can still be undone.

Evidence, strongest first; each needs a **unique** match on both sides, otherwise the pair is
left as delete + add:

1. Same `(device, inode)` and the same mtime or size. A rename/`mv` within a filesystem keeps
   the inode; the extra check guards against an inode reused by an unrelated new file.
2. Same file name, size and mtime. Covers `mv` across filesystems (copy + delete preserving mtime).

Not recognised (treated as new files): copies that do not preserve mtime, and a file that is both
moved and rewritten in place (new size and mtime, so nothing left to prove identity). Moves
between two scans are detected as long as both ends are seen in the same pass; a watcher batch
split between the delete and the create is the one gap (the full scan does not close it either,
because the row is already gone).

`tracks.device`/`inode` are backfilled by the first scan after upgrading (no tag re-reads).
Network filesystems may report unstable inodes; rule 2 still applies there.
Renaming 10k files costs about 3 s (mostly FTS trigger updates), versus 1.3 s for a first scan.

Migrations: batch mode rebuilds a table and drops its triggers, so `0002` uses plain
`ALTER TABLE ADD COLUMN`; do the same for `tracks`, or recreate the FTS triggers.

## Authentication

Local accounts, on by default (`OVERTURE_AUTH_ENABLED=false` hands control to a reverse proxy or
a trusted network; the server then logs a warning and treats everyone as an administrator).

- **Users** (`users` table): case-folded username, scrypt-hashed password (stdlib, no extra
  dependency; parameters are stored per hash so they can be raised later), role `admin` or `viewer`.
  Passwords: 8 to 256 characters, not equal to the username.
- **Sessions**: a random 256-bit token in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` over HTTPS);
  only its SHA-256 is stored, so a leaked database cannot be replayed. Expiry slides (30 days by
  default, `OVERTURE_SESSION_DAYS`). Logout, a password change (other sessions only) and an admin's
  password reset or user deletion revoke sessions.
- **Roles**: every `/api` route except `/api/health` and `/api/auth/*` needs a session. Reads work
  for both roles; anything that writes (stage, apply, undo, discard, scan, cancel, Navidrome calls,
  user management) needs `admin`. The last administrator cannot be demoted or deleted.
- **CSRF**: besides `SameSite=Lax`, state-changing requests must carry an `X-Overture-Client`
  header, which a cross-site page cannot add without a CORS preflight (never granted). This includes
  the public `setup`, `login` and `logout` routes, so another website cannot sign a visitor in or out.
- **Brute force**: five failed logins for one (client address, username) lock that pair for five
  minutes (HTTP 429, `Retry-After`), and 30 failures from one address across all usernames lock that
  address for the same time; unknown usernames cost the same time as wrong passwords and return the same
  error. The counters are in memory, so they reset on restart.
- **First run**: with no users, the server prints a one-time *setup code* in its log; the UI's
  setup screen needs it to create the first administrator, so a stranger reaching a fresh instance
  cannot claim it. Alternatives: `OVERTURE_ADMIN_USER`/`OVERTURE_ADMIN_PASSWORD`, or the CLI.
- **CLI** (works while the server is down, and is the recovery path for a lost admin password):
  `overture user list | add NAME [--admin] | passwd NAME | delete NAME` (`--password-stdin` for scripts).
- **Headers**: `Cache-Control: no-store` on API responses (artwork sets its own policy), `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin` and a CSP restricting
  everything to the same origin.

Not included: HTTPS (terminate TLS in a reverse proxy; set `--proxy-headers`/`--forwarded-allow-ips`
on uvicorn if it is not on localhost), password-reset email, 2FA, OIDC/SSO, per-user audit trail,
Navidrome-delegated login. Each session is identified only by its cookie, so anyone who can read
the cookie (for example over plain HTTP on an untrusted network) can act as that user.

## Audit

`POST /api/audit/run` queues an `audit` job: a single read-only pass over the index in which every
check sees each track once (`audit/checks/`, wired up in `audit/runner.py`). Findings replace those
of the previous run (one short write at the end, so the database is never locked for long) and are
browsed per check in the Audit tab.

| Check | What it flags | Fix |
|---|---|---|
| `missing_title/artist/album/track_number/date/genre` | Basic tags absent | none |
| `missing_cover` | No embedded cover | embed `cover.jpg`/`folder.jpg`/`front.jpg` from the track's folder (shrunk to 1000 px JPEG); folders without one are skipped |
| `cover_mismatch` | One album, different covers (or only some tracks have one) | copy the most common cover, if it has a clear majority |
| `whitespace` | Repeated spaces or tabs inside a value | collapse |
| `invalid_date` | Not `YYYY`, `YYYY-MM` or `YYYY-MM-DD` | for simple separators (`2019/5/1`) |
| `artist_spelling` | One artist spelled several ways (case, accents, punctuation) | most common spelling, if it has a clear majority |
| `genre_spelling` | One genre spelled several ways (`Hip-Hop` / `Hip Hop`) | most common spelling, if it has a clear majority |
| `album_consistency` | Tracks of one album with different date, title or album artist | most common value, if clear |
| `compilation_flag` | Four or more tracks by many different artists, not marked as a compilation | set `compilation` and album artist `Various Artists` |
| `track_numbers` | Duplicate numbers, gaps, number above total, disagreeing totals | none |
| `duplicates` | Same artist, title and album on several files | none |

A fix is never written directly: "Stage fix" (or "Stage all fixes" for a check) creates an ordinary
changeset to review, apply and undo. Findings carry a stable fingerprint built from track ids (which
survive renames, see move detection), so a dismissal persists across runs and can be restored.
Findings reflect the index at the time of the run; re-run after large edits. `GET /api/tracks?ids=`
backs the "Tracks" link on each finding.

Adding a check: subclass `Check`, yield `Finding`s from `observe`/`finish`, register it in `all_checks()`.

## Artwork

The *cover* is the front-cover picture embedded in the file (FLAC picture type 3, ID3 `APIC` type 3;
if a file has no front cover, its first picture counts). It is a tag field like any other: the index
stores `tags.cover`, the SHA-1 of the image bytes, so audits, diffs and drift checks compare covers
with no extra machinery. Other pictures (back cover, booklet) are left alone.

- **Edits go through changesets.** Upload an image (`POST /api/artwork`, raw JPEG/PNG body, 16 MB,
  10000 px; `?max_px=1000&jpeg=true` shrinks and/or converts it first, which the UI does by default) to get its id, then stage `{"set": {"cover": "<id>"}}` or `{"clear": ["cover"]}`.
  Before replacing or removing a cover, the write saves the old image, which is what makes cover
  edits undoable like everything else.
- **Blob store:** `<data_dir>/artwork/ab/<sha1>`, content-addressed and immutable, so images are
  served with long-lived cache headers (`GET /api/artwork/{sha}`). Thumbnails (64, 128, 256 or 512 px
  JPEG, Pillow) are cached under `<data_dir>/thumbs`.
- **Viewing:** `GET /api/tracks/{id}/art` and `GET /api/albums/art?album_key=` extract the image from
  the file the first time (ETag/304 afterwards); `GET /api/albums` includes a `cover` flag.
- **Audit:** `missing_cover` and `cover_mismatch`, both with staged fixes (embed the folder image; copy the
  majority cover). Fixes carry placeholders (`@folder`, `@from:<track id>`) that are resolved to stored images
  when the fix is staged, since the index only knows image hashes.
- Upgrading re-reads every file once (migration 0006 zeroes the stored mtimes) to fill in the hashes.

Not built: fetching covers from the web, picking `cover.jpg` from the folder, resizing on embed.

## MusicBrainz enrichment

Interactive and album-scoped: nothing contacts MusicBrainz unless someone opens an album's *Match* page.

1. **Candidates** (`GET /api/enrich/candidates?album_key=`): the album's artist and title (majority
   vote over its tracks; without tags, the folder name parsed as `Artist - Album (Year) [FLAC]`, then the parent
   folder, never the library root) are searched on MusicBrainz. The Match page shows the guess
   (`GET /api/enrich/guess`) in boxes (artist, album, year) so you can correct it; `artist=`/`album=`/`year=` on
   `/candidates` override it. A year (from the tags, or the folder name) triggers a second search restricted to
   that year and ranks releases from it first, because many releases of an album share a title and the local
   files often differ a little from the original (a track split or merged). Releases whose tracks were actually
   compared are listed before estimated ones. The four most
   promising hits (ranked by track-count fit and MusicBrainz's own score) are fetched in full and
   matched against the local tracks, so the list shows "5/5 tracks matched" instead of bare names.
2. **Matching** (`providers/matcher.py`): by disc and track number when the titles do not contradict
   it, then identical titles, then close titles (similarity above 0.85). Every release track is used
   at most once. A local track that matches nothing (a song split in two, a bonus track) cannot get
   track-level data, but it still gets the album-level fields you chose: release id, album title, album
   artist, date, and the artist the matched tracks share. If *no* track matches, nothing is staged.
3. **Stage** (`POST /api/enrich/stage`): the user picks which groups to take: ids, album title, album
   artist and date (ticked by default: they describe the album), plus track titles, track artists and
   track/disc numbers and totals (opt-in: they overwrite what is there). Bulk accept of suggestions takes ids only. The
   result is an ordinary changeset to review, apply and undo.

Being a good citizen: requests are spaced 1.1 s apart process-wide, a 429/503 is retried up to three times
(waiting 2, 4, 8 s or `Retry-After`) and makes the spacing grow (doubling, up to 8 s; it eases back as requests
succeed), and responses are cached in the database for 14 days (`OVERTURE_MUSICBRAINZ_CACHE_DAYS`).
MusicBrainz requires clients to identify themselves, so lookups are refused until
`OVERTURE_MUSICBRAINZ_USER_AGENT` contains contact details (`Overture/0.1 (you@yourdomain.example)`).
Album and artist names are sent to MusicBrainz, which is why this is never done in the background.

Not built: AcoustID fingerprinting, Discogs, genres from MusicBrainz tags, bulk matching of the whole
library (the provider layer is plain functions, so it would be a job over `find_candidates`).

**Artist summary** (`GET /api/enrich/artist?artist_key=`): opening an artist's albums (Artists tab) looks the
artist up by exact name (case-insensitive; no guess when nothing matches) and shows type, area, active years, genres
and links (website, Wikidata, Discogs, ...) from MusicBrainz. MusicBrainz has no biographies or images; those would
come from the linked sites. Responses are cached like every other lookup; nothing is written to the files.

## Batch operations

`ops/` holds pure functions that turn tracks plus parameters into tag patches; `POST /api/ops/{name}`
loads the selected tracks from the index, runs the operation and stages the patches as a changeset,
so every operation gets the same preview, conflict check, apply and undo (`GET /api/ops` lists them).

| Operation | Parameters |
|---|---|
| `find_replace` | `field`, `find`, `replace`, `regex`, `case_sensitive`, `whole_value` (a plain replacement is literal; with `regex` it may use `\1`) |
| `renumber` | `order` (`path` natural order, `title`, `current`), `start`, `set_total`: numbers each album and disc 1..n |
| `from_filename` | `pattern` such as `{track} - {artist} - {title}` (`{disc}` `{album}` `{album_artist}` `{year}` `{genre}` `{skip}`), `use_folder`; files that do not match are skipped and reported |
| `change_case` | `fields`, `style` (`title`, `sentence`, `lower`, `upper`) |

| `rename_from_tags` | `template` such as `{albumartist\|artist}/{album} ({year})/{disc:02}-{track:02} {title}`, `move` (folders allowed; paths are relative to the library root, otherwise the file keeps its folder), `folder` (with `move`: folders placed before the template, e.g. `{albumartist\|artist}/{album}`), `companions` (default true) |

An operation that would change nothing answers HTTP 409; bad parameters (an invalid regex, an unknown
placeholder) answer 422. At most 20 000 tracks per call. The UI exposes them under "Batch tools" in
the edit panel. Not built: saved presets, filename templates for *renaming files* from tags.

## Backups

Undo restores tags; a backup restores the whole file, for the case where a bug or a failing disk ever
damages one. Set `OVERTURE_BACKUP_DIR` and every apply saves each file just before rewriting it
(`changes/backup.py`). Writes replace a file by renaming a fresh copy over it, so the original inode
lives on as long as something links to it: the backup is a **hard link** where the filesystem allows
(instant, no extra copy until the file is rewritten), otherwise a copy. Keep the backup directory on the
same filesystem as the music if you can.

- Layout: `<backup_dir>/cs000012/<library root name>/<relative path>` plus `manifest.jsonl`.
- The first backup of a file in a changeset wins, so retrying an apply never overwrites the true original.
- If a backup cannot be made, that file is *not* written (the item fails and can be retried).
- Undo does not make backups. Backups older than `OVERTURE_BACKUP_KEEP_DAYS` (default 30, 0 = forever)
  are pruned at startup and after each apply.
- CLI: `overture backup list | restore ID [--yes] | prune`. A restore overwrites the current files, audio
  included; run `overture scan` afterwards (or let the watcher notice).

### Renaming files

`rename_from_tags` is the one operation that moves files, so it has extra guardrails:

- A rename is stored on the changeset item as the pseudo-field `path` (new path in `patch`, old in
  `before`), so it is diffed, conflict-checked, backed up and undone like a tag. Tags are written first, then
  the file is renamed; an interrupted run is finished by running apply again.
- Targets are built per path component: a `/` inside a tag value is replaced, `..` is rejected, names are
  NFC-normalized, stripped of characters that are illegal on common filesystems and capped in length.
  A target outside the library roots is refused at staging.
- Existing files are never overwritten: collisions (with a file on disk or between two tracks of the
  same operation) are skipped and reported at staging, and re-checked at apply time (the item becomes a conflict).
- The track keeps its database id, staged edits in other changesets follow it, and directories emptied
  by the move are removed up to (never including) the library root.
- **Companion files:** when *every* audio file of a folder moves to one new folder, its non-audio files
  (`cover.jpg`, `.cue`, `.log`... but not dotfiles) move with it, so albums are not split from their art.
  Folders that contain subfolders, partial moves and folders shared by several albums are left alone;
  `companions=false` turns this off. Companions are staged as items without an index row (they are
  moved, backed up and undone like tracks, but never read or tagged).
- **Navidrome** may identify files by path and treat a renamed file as a new track, losing play counts,
  ratings and playlist entries. Rename before you start listening, or accept the loss.

## Overview

`GET /api/stats` (UI: Overview tab, the landing page) returns totals (tracks, albums, artists, bytes), a
breakdown by format and decade, the top genres and, per tag, how many tracks lack it (each count links to
the Audit tab). It scans the index with JSON functions, so the result is cached for 30 seconds.

## Search language

`GET /api/search?q=` accepts plain words (prefix-matched over title, artist, album and path, ranked)
plus qualifiers, all combined with AND (`library/search.py`):

| Qualifier | Meaning |
|---|---|
| `artist:` `album:` `title:` `albumartist:` `path:` | match one column; quote phrases: `album:"ok computer"` |
| `year:1997`, `year:1990..1999` | release year (from `date`) |
| `genre:rock` | genre contains the text (case-insensitive) |
| `format:flac` (or `ext:`) | file format |
| `has:cover`, `missing:genre` | tag present / absent (`cover`, `genre`, `date`, `album`, `title`, `artist`, `albumartist`, `mbid`, `composer`, `comment`, `compilation`) |
| `-genre:rock`, `-has:cover`, `-format:mp3` | negate a filter (not available on text columns) |

A query with only qualifiers lists matches by path. Misused filters (`year:abc`, `format:xyz`, an unknown
`has:` name) answer HTTP 422 with a message; an unknown `word:` prefix is just text. Every value is a
bound SQL parameter or a sanitized FTS5 expression, never interpolated.

### Bulk matching (suggestions)

`POST /api/enrich/suggest` (UI: Matches tab, *Find matches*) queues a background job that looks up every
album with a title, at least three tracks and no MusicBrainz release id on any track. An album becomes a
*suggestion* only when the best release is **a perfect fit**: every local track matches, the track count
is equal, the fit score is at least 0.9 and it beats the runner-up by at least 0.05. Everything else is
left alone. Nothing is written to files: suggestions are reviewed in the UI and *Accept selected* stages
**one** changeset (release and recording ids by default), which is applied, diffed and undone like any
other. Rejected suggestions are remembered.

The job is slow on purpose (the 1.1 s request spacing applies, and each album costs a search plus up to two
release lookups), cancellable from the Jobs tab, resumable (albums that already have a suggestion are
skipped; responses are cached for 14 days) and, if MusicBrainz keeps rate limiting, pauses for a minute (still
cancellable) and retries the album, up to three times before it stops with an error, keeping what it found.

## Settings page

`config.Settings` still reads the environment and `.env`. A whitelist of settings (`runtime_settings.SPECS`)
can also be changed from the UI: values are validated by constructing `Settings` with them, stored in the
`app_settings` table, loaded into `config.set_overrides` when the engine is created, and layered over the
environment by `get_settings()` (so everything that calls it, including the running worker and the Navidrome
notifier, sees a change at once). Settings read only at startup (library folders, watcher, scan schedule) are
flagged `restart` and reported as `pending_restart` until the server has restarted with the saved value.
Not editable on purpose: the data folder, `auth_enabled` (would allow locking yourself out) and the bootstrap
admin credentials. The Navidrome password is stored in the database in clear text (the same trust level as
`.env`) and is never returned by the API.

## Duplicate resolution and the trash

The `duplicates` audit check groups files with the same artist, title and album. `library/duplicates.py`
describes the copies of a group (format, size, bitrate from size and length, tag count, cover, age) and
suggests one to keep: lossless first, then bitrate in 32 kbps steps, then tag completeness and a cover, then
the oldest file. Removing a copy never deletes it: `library/trash.py` moves it to
`<trash_dir>/<batch>/<original path>` (rename, or copy, verify the size and delete across filesystems),
records it in `trashed_files`, and drops it from the index. Restore moves it back (refusing to overwrite) and
queues a `reconcile` job; deleting for good removes the files and marks the rows `purged`. The trash folder
may not be inside a library root (it would be indexed as music again), and nothing is moved in read-only
mode. API: `GET /duplicates/{finding}`, `POST /duplicates/{finding}/resolve`, `POST /duplicates/resolve-all`,
`GET /trash`, `POST /trash/{batch}/restore`, `DELETE /trash/{batch}`. Changesets that staged edits for a
removed track show that track as missing when applied.
