# Trying the UI

How to run Overture against a throwaway demo library and click around. Run everything from the
repo root.

## 1. One-time setup

```sh
source .venv/bin/activate        # the venv uses Python 3.14.8 (see .python-version)
pip install -e ".[dev]"          # only needed after pulling new code or dependencies
```

If `.venv` is missing: `pyenv install -s && python -m venv .venv`, then the two lines above.

## 2. Start the demo

```sh
scripts/demo.sh
```

Open <http://localhost:8000/> and sign in as **demo** / **demo-password** (an administrator;
the script creates it through `OVERTURE_ADMIN_USER`/`OVERTURE_ADMIN_PASSWORD`).

The script creates 14 tagged FLAC and MP3 files (Radiohead, Björk, Miles Davis) under
`/tmp/overture-demo/music`, keeps the database in `/tmp/overture-demo/data`, and starts the
server on that folder. The library is indexed at startup.

```sh
scripts/demo.sh ~/overture-demo 9000   # custom folder and port
rm -rf /tmp/overture-demo              # start over (then run the script again)
```

## 3. What to try

Pages are in the sidebar on the left: Overview, then the categories Library (Artists, Albums, Songs, Directories), Tools (Audit, Matches), Changes (Staged, Applied, Undone; Staged and Matches show how many are waiting), System (Status, Jobs, Trash) and Settings (Library, Safety, Integrations, Accounts).

1. **Browse:** the Library → Songs page lists everything. Press Scan on the System → Status page to index again.
2. **Search:** click the magnifying glass at the top right (or press `/`) and type. Suggestions for artists, albums
   and songs appear as you type and tolerate typos ("beatels" finds The Beatles); pick one, or press Enter for the full
   search results. Matching ignores accents and case, and works on prefixes: "bjork" finds Björk.
   Qualifiers narrow it down: `artist:radiohead`, `year:1990..1999`, `genre:rock`, `has:cover`,
   `missing:genre`, `-format:mp3` (hover the search box for the full list). *Select all matching* under
   the list selects every result, across pages, for a batch edit.
   Songs, Albums, Artists and Directories have a frozen bar on top. Its search box on the left narrows the list as you type
   (it understands the same qualifiers). The **Filter** button on the right: tick
   tags a track is missing (genre, date, cover…) and/or audit results (inconsistent covers, duplicate tracks…),
   press Apply, and the list shows only the matching tracks (albums and artists with at least one). Settings → Theme (the paint brush) switches the colour theme (Apple red, Spotify green, Ocean blue, Violet, Sunset orange) and light/dark/system; it applies to your browser only. The gear button next to the filter button sets the row spacing (Compact, Normal or Comfortable; remembered per browser). On Directories the tree itself narrows to folders holding matching tracks, with their counts. The choice follows you from page to page (an artist's albums, the sidebar) until you change it. The choice is
   kept in the address, so it can be bookmarked; the ✕ on the chip next to the title removes it. Audit results
   come from the last audit run.
3. **Edit several tracks:** click a track, Shift-click another to select the range
   (Ctrl/⌘-click toggles one), change a field in the right panel, press **Stage**. **Apply** (next to Stage) writes the edit to the files at once instead: the page stays where it is, the edited rows update in place, and the change is still recorded under Changes → Applied so it can be undone. While you type in Artists, Album, Album artist, Genres, Composers, Comment or Compilation, a drop-down offers values already used in the library (in lists, for the part after the last `;`). The sidebar folds to its icons with the button at the top left (hover an icon to see its name). The cover block has a search (magnifier) button (enabled once the album has a MusicBrainz release id) that downloads the front cover from the Cover Art Archive, and the match dialog has a *Cover art* option that puts the release's cover on every track. A **Match on MusicBrainz…** button below the fields opens the match dialog for the selected tracks' album; it is greyed out (hover for why) when the selection spans several albums or has no album title. The panel folds away with the » arrow at its top (and « brings it back).
   Fields where the selected tracks differ show ‹mixed›; only fields you touch are changed.
   The × button removes a tag. List fields (artists, genres) take `;`-separated values.
4. **Review and apply:** the Changes → Staged page shows old → new per file. Press **Apply** and watch the
   progress in the header.
5. **Undo:** press **Undo** on the same changeset.
6. **See a conflict:** stage a change, then edit one of those files outside Overture:

   ```sh
   python -c "from mutagen.flac import FLAC; f=FLAC('/tmp/overture-demo/music/Björk/Homogenic/01 Hunter.flac'); f['title']='Changed elsewhere'; f.save()"
   ```

   Applying now marks that file as a conflict and leaves it untouched. Within a few seconds the
   filesystem watcher also updates the index with the outside edit.
7. **Accounts:** open Settings → Accounts, add a *viewer*, sign out and sign in as them: they can
   browse and search but the edit panel, Apply and Undo are gone (and the API refuses
   them with 403). Changing a password signs that user out everywhere else.
8. **Moves:** rename an album folder in Finder, then look at Tracks. The tracks keep their
   identity, and any staged changeset follows them.
9. **Overview:** the landing page shows totals, formats, decades, top genres and what is missing.
10. **Audit:** open the Audit tab and press *Run audit*. Break something first for a better demo, for
    example give one Radiohead track the artist `radiohead` (lower case) with
    `python -c "from mutagen.flac import FLAC; f=FLAC('/tmp/overture-demo/music/Radiohead/OK Computer/01 Airbag.flac'); f['artist']='radiohead'; f.save()"`,
    then audit: *Inconsistent artist names* offers *Stage fix*, which opens an ordinary changeset.
11. **Batch tools:** select tracks, open *Batch tools* at the bottom of the edit panel: find and replace,
    renumber, tags from file names, change case, rename files from tags (try
    `{track:02} - {title}`, then undo it from Changes → Applied).
12. **Cover art:** select an album's tracks, the upload (↑) button (or the search (magnifier) button, which finds it on the Cover Art Archive and writes it to the files at once, leaving other pending edits alone) in the edit panel, stage, apply. The Albums
    tab then shows the cover.
13. **Columns:** in the track list, drag a header to move a column, drag its right edge to resize, and
    right-click a header (or press ⋯) to show or hide columns, including *Path (folders)*, *Filename*
    *Length*, *Added on* and *Format* in the track list. The layout is remembered per list in this browser.
14. **Album page:** click an album on the Albums tab for its cover, totals, genres, formats, folder, MusicBrainz
    release state, open audit findings about it and its tracks. *Edit tags* opens its tracks in the editor.
15. **Artists:** the Artists tab lists main artists (album artist, else first track artist) with album and
    track counts; a row opens that artist's albums.
16. **Status:** (administrators) library folders and counts, the last scan and last full rescan, watcher,
    safety, MusicBrainz and Navidrome settings. *Scan* and *Full rescan* live here; run a full rescan after
    an upgrade that records new information (it re-reads every file).
17. **Settings:** (administrators) change library folders, watching, safety (read-only, backups, sign-in
    length), MusicBrainz and Navidrome without editing `.env`. Saved values win over the environment;
    *Reset* goes back to it. Settings marked "applies after a restart" are read at startup only.
18. **Duplicates:** Audit → *Duplicate tracks* → *Compare…* shows the copies side by side (format, size,
    bitrate, tags, cover) with a suggested keeper. *Keep selected* moves the other copies to the **Trash**
    tab, where *Restore* puts them back and *Delete permanently* removes them for good. *Keep suggested,
    trash the rest* does this for every group at once.
19. **MusicBrainz:** Albums tab, *Match* (also on the album page): a dialog opens over your view. Needs `OVERTURE_MUSICBRAINZ_USER_AGENT` with a real contact
    address (see `.env.example`) and internet access; two steps: pick the release, then see your tracks against its tracks, choose what to take and see exactly what would change, then **Apply** (writes at once, undo stays available) or **Stage**; **Close** or Esc leaves.

20. **Directories:** Library → Directories shows your folders as a tree. Choosing one lists the tracks in it and in its
    subfolders, with the same columns (minus path and filename) and editor as Songs.

## Using your own music

```sh
export OVERTURE_LIBRARY_ROOTS=/path/to/a/COPY/of/some/music
export OVERTURE_DATA_DIR=$HOME/overture-data
uvicorn overture.main:app --port 8000
```

Use a **copy** while experimenting: Apply rewrites tags in the files. Supported formats are
in `tag-schema.md` (FLAC, MP3, Ogg, Opus, M4A, WAV, AIFF, WavPack, WMA and more). Set `OVERTURE_READ_ONLY=true` to make every write fail safely. Navidrome
settings (`OVERTURE_NAVIDROME_*`) are optional and not needed for the UI; see
`navidrome-setup.md`.

Authentication is on. On the first start with no users the server log prints a one-time
**setup code**; open the UI and use it to create the administrator. Or skip that screen by setting
`OVERTURE_ADMIN_USER` and `OVERTURE_ADMIN_PASSWORD`, or run `overture user add NAME --admin`.
See `architecture.md` (Authentication) for roles and the security model.

## Troubleshooting

- **Empty track list:** check the server log for "library root missing", or press Scan on the Status page.
- **Port in use:** pass another port, `scripts/demo.sh /tmp/overture-demo 8001`.
- **Page looks stale after a code change:** hard-refresh. The UI is served as plain files
  with no build step.
- **`overture`/`uvicorn` not found:** the venv is not active (`source .venv/bin/activate`).

## Running the automated tests

```sh
pytest                  # Python tests (about 6 s)
node --test web/test    # UI logic tests, no npm install needed
pytest -m perf -s       # large-library benchmark (optional)
```
