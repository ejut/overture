# Architecture

Module map (see `src/overture/`):

| Package | Responsibility |
|---|---|
| `tagio` | Only code that touches audio files; format handlers behind `TagHandler` |
| `domain` | Canonical tag model, validation, normalization |
| `library` | Full/incremental scanner, watcher, move/delete reconciliation, queries |
| `db` | SQLite (WAL) engine, tables, FTS5, repositories |
| `changes` | Changeset engine: stage, diff, conflict check, apply, undo |
| `ops` | Batch operations that emit patches |
| `providers` | MusicBrainz / AcoustID / Discogs, matcher, rate limiting, cache |
| `artwork` | Extraction, embedding, thumbnails |
| `audit` | Library health checks |
| `integrations` | Navidrome client |
| `jobs` | Persistent queue, workers, progress |
| `security` | Auth, path sandboxing |
| `api` | Thin REST layer |

Flow: edit / batch rule / enrichment -> TagPatch -> Changeset (staged) -> preview -> apply job
-> atomic tag write + journal -> re-index touched paths -> debounced Navidrome rescan.

## Library index

- `scan` walks the roots, diffs `(mtime_ns, size)` against the `tracks` table, reads tags only
  for new/changed files (process pool), and upserts in batches. Dot-files are skipped.
- Safety: a scan refuses (changing nothing) if a root is missing or an indexed root now holds
  no audio (unmounted volume); rows under a directory that errored during the walk are never
  deleted; unreadable files are reported, not fatal.
- Not yet handled: detecting moves/renames (they appear as remove + add).
- Search is FTS5 (prefix, accent-insensitive) kept in sync by triggers. Lists use keyset
  pagination (`cursor` is an opaque string). Album identity: MusicBrainz release id, else
  album artist + album title, else the folder (`domain/normalize.py`).
- Measured on a synthetic library of tiny files: 100k tracks first scan 8.6s, no-change
  rescan 1.0s, full paging 0.8s, search 16ms. Real files with large embedded art will be
  slower on first scan (I/O bound); rescans stay cheap.
