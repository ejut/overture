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
