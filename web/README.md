# Web UI

Plain HTML, CSS and ES modules: no build step, no dependencies. The backend serves this
directory at `/` (`OVERTURE_WEB_DIR`, default `web`), so `uvicorn overture.main:app` from the
repo root is all you need; the Docker image copies it as is.

| File | Role |
|---|---|
| `index.html`, `app.css` | Shell and styles (dense layout, light/dark via `prefers-color-scheme`) |
| `js/app.js` | Hash router (`#/tracks`, `#/albums`, `#/changes/<id>`), search, scan button |
| `js/filterbar.js` | The frozen bar above Songs / Albums / Artists / Directories: a live search box (`find=`) and the Filter drop-down; both live in the hash (`missing=`, `audit=`) |
| `js/suggest.js` | Typeahead under the top-bar search, from `GET /api/suggest` |
| `js/directories.js` | Directories page: folder tree (from `GET /api/folders`) beside the tracks of the chosen folder and its subfolders |
| `js/icons.js` | Inline SVG line icons for the sidebar |
| `js/nav.js` | Sidebar: Overview plus Library / Tools / Changes / System / Settings headers with their pages (admin-only entries hidden for viewers) |
| `js/grid.js` | Virtualized table: pages load on scroll (keyset cursors) and only rows near the viewport are in the DOM |
| `js/tracks.js`, `js/albums.js` | Browse views (click, Shift-click range, Ctrl/⌘-click toggle) |
| `js/theme.js` | Colour themes and light/dark (`data-theme`, `data-scheme` on `<html>`), the Theme page |
| `js/artist.js` | One artist: hero with MusicBrainz info, albums as covers |
| `js/editor.js` | Side panel: edit the selection (mixed values shown as ‹mixed›), stage a changeset |
| `js/changes.js` | Review the diff, apply, undo, discard |
| `js/overview.js` | Library overview: totals, formats, decades, genres, what is missing |
| `js/jobs-view.js` | Jobs tab: recent jobs, results, errors, unreadable files, cancel |
| `js/suggestions.js` | Matches tab: review and accept bulk MusicBrainz suggestions |
| `js/jobs.js` | Polls active jobs; progress in the header, result in the status bar |
| `js/logic.js` | Pure helpers, unit-tested: `node --test "web/test/*.test.js"` |

Tag values come from files, so every value is inserted as text (`js/dom.js`), never as HTML.

Shortcuts: `/` focus search, `Esc` deselect, `Ctrl/⌘-A` select all loaded rows, arrow keys / Page Up / Page Down / Home / End move the selection (Shift extends it), Space toggles the current row. "Select all matching" under the list loads every remaining page (up to 20 000 tracks, the limit of one batch operation) and selects them.
Sorting: click the #, Title, Artist or Album header (not available for search results, which are ranked).
Rows must be one line each: the grid assumes a uniform row height. Not built yet: jumping to an arbitrary position in a very long list (keyset cursors only go forward).
