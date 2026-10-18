# Web UI

Plain HTML, CSS and ES modules: no build step, no dependencies. The backend serves this
directory at `/` (`OVERTURE_WEB_DIR`, default `web`), so `uvicorn overture.main:app` from the
repo root is all you need; the Docker image copies it as is.

| File | Role |
|---|---|
| `index.html`, `app.css` | Shell and styles (dense layout, light/dark via `prefers-color-scheme`) |
| `js/app.js` | Hash router (`#/tracks`, `#/albums`, `#/changes/<id>`), search, scan button |
| `js/grid.js` | Table that loads pages on scroll using the API's keyset cursors |
| `js/tracks.js`, `js/albums.js` | Browse views (click, Shift-click range, Ctrl/⌘-click toggle) |
| `js/editor.js` | Side panel: edit the selection (mixed values shown as ‹mixed›), stage a changeset |
| `js/changes.js` | Review the diff, apply, undo, discard |
| `js/jobs.js` | Polls active jobs; progress in the header, result in the status bar |
| `js/logic.js` | Pure helpers, unit-tested: `node --test web/test` |

Tag values come from files, so every value is inserted as text (`js/dom.js`), never as HTML.

Shortcuts: `/` focus search, `Esc` deselect, `Ctrl/⌘-A` select all loaded rows.
Sorting: click the #, Title, Artist or Album header (not available for search results, which are ranked).
Not built yet: row virtualization (rows are appended as you scroll).
