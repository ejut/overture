import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { filterQuery, isFiltered } from "./filterbar.js";
import { dateLabel, prefs } from "./prefs.js";
import { getCovers } from "./density.js";
import { grid } from "./grid.js";
import { trackMenu } from "./menus.js";
import { loadRoots, relativePath } from "./roots.js";
import { FIELDS, buildPatches, extension, filename, folder, formatAdded, formatLength, formatValue, rangeBetween, trackLabel } from "./logic.js";
import { finished } from "./jobs.js";
import { session } from "./session.js";

/** A cell value that links to another page without selecting the row it is in. */
function link(text, href, title) {
    if (!text) return "";
    return h("a", { class: "cell-link", href, title, onclick: (e) => e.stopPropagation() }, text);
}

/** Track table for the whole library, one album, one artist, or search results. */
export function tracksView(
    { albumKey, artistKey, q, ids, selectId, folder: inFolder, route = "tracks", layoutKey = "tracks", exclude = [], leading = [], sortable = true, covers = true, sort = "path", dir = "asc" },
    selection,
    toast,
) {
    let anchor = null;

    const rank = (c) => (leading.includes(c.id) ? leading.indexOf(c.id) : leading.length); // `leading` columns come first
    const MAX_SELECT_ALL = 20000;
    const g = grid({
        layoutKey,
        // album covers in a leftmost column of their own, switched in the list options (not with the column menu)
        lead: covers
            ? {
                  enabled: getCovers,
                  width: (rowH) => rowH + 10,
                  cell: (t) => {
                      const none = () => h("span", { class: "thumb art fit none" }, "♪");
                      if (!t.tags.cover) return none();
                      const img = h("img", { class: "thumb art fit", loading: "lazy", alt: "", src: `/api/albums/art${qs({ album_key: t.album_key, size: 64 })}` });
                      img.addEventListener("error", () => img.replaceWith(none()));
                      return img;
                  },
              }
            : undefined,
        footAction: {
            label: "Select all matching",
            onClick: async (grid) => {
                const n = await grid.loadAll(MAX_SELECT_ALL);
                selection.add(grid.rows());
                toast(n >= MAX_SELECT_ALL ? `Selected the first ${n.toLocaleString()} (the limit for one batch)` : `Selected ${n.toLocaleString()} tracks`);
            },
        },
        // Search results are ranked by relevance, so only the plain listing can be re-sorted.
        sort: q || !sortable ? undefined : { key: sort, dir },
        onSort:
            q || !sortable
                ? undefined
                : (key, d) => {
                      // Re-sort in place: no page rebuild, so nothing blinks and the scroll position stays.
                      sort = key;
                      dir = d;
                      const params = new URLSearchParams(location.hash.split("?")[1] ?? "");
                      params.set("sort", key);
                      params.set("dir", d);
                      history.replaceState(null, "", `#/${route}?${params}`);
                      g.setSort({ key, dir: d });
                      g.reload(true);
                  },
        empty: isFiltered() ? "No tracks match the filter." : q ? "No matches." : inFolder ? "No tracks in this folder." : "No tracks yet. Press Scan to index the library.",
        isSelected: (t) => selection.has(t),
        onError: (err) => toast(err.message, true),
        fetch: async (cursor) => {
            if (q) {
                const found = await api(`/search${qs({ q, cursor, limit: 200, ...filterQuery() })}`);
                return { items: found.items, next: found.next_cursor };
            }
            const page = await api(
                `/tracks${qs({ cursor, limit: 200, album_key: albumKey, artist_key: artistKey, ids, folder: inFolder, recursive: inFolder ? true : undefined, sort, dir, ...filterQuery() })}`,
            );
            return { items: page.items, next: page.next_cursor };
        },
        onRow: (track, index, e) => {
            if (e.shiftKey && anchor != null) {
                selection.add(rangeBetween(anchor, index).map((i) => g.rows()[i]));
            } else if (e.metaKey || e.ctrlKey) {
                selection.toggle(track);
            } else {
                selection.replace([track]);
            }
            anchor = index;
            active = index;
        },
        onEdit: session.canWrite ? (track, col, td) => editCell(track, col, td) : undefined,
        // right-click: act on the song (a song outside the selection becomes the selection, as in a file manager)
        onContext: (track, index) => {
            if (!selection.has(track)) {
                selection.replace([track]);
                anchor = active = index;
            }
            return trackMenu(track, { selection, toast });
        },
        columns: [
            {
                id: "title",
                edit: "title",
                label: "Title",
                width: 260,
                sort: "title",
                cell: (t) => t.title || filename(t),
            },
            {
                id: "length",
                label: "Length",
                width: 64,
                cls: "num",
                sort: "length",
                cell: (t) => formatLength(t.length_s),
            },
            {
                id: "artist",
                edit: "artists",
                label: "Artist",
                width: 180,
                sort: "artist",
                cell: (t) => link(t.artist, `#/albums?artist=${encodeURIComponent(t.artist_key)}`, "Open this artist"),
            },
            {
                id: "album",
                edit: "album",
                label: "Album",
                width: 200,
                sort: "album",
                cell: (t) => link(t.album, `#/album/${encodeURIComponent(t.album_key)}`, "Open this album"),
            },
            {
                id: "track",
                edit: "track_number",
                label: "Track",
                width: 68,
                cls: "num",
                sort: "track",
                cell: trackLabel,
            },
            {
                id: "year",
                edit: "date",
                label: dateLabel(),
                width: prefs.id3 === "2.3" ? 56 : 90,
                cell: (t) => (prefs.id3 === "2.3" ? (t.tags.date ?? "").slice(0, 4) : (t.tags.date ?? "")),
            },
            {
                id: "genre",
                edit: "genres",
                label: "Genre",
                width: 140,
                cell: (t) => t.tags.genres.join("; "),
            },
            {
                id: "path",
                label: "Path",
                name: "Path (folders)",
                width: 300,
                hidden: true,
                cls: "muted",
                sort: "path",
                cell: (t) => relativePath(folder(t)),
            },
            {
                id: "filename",
                label: "Filename",
                width: 220,
                hidden: true,
                cls: "muted",
                cell: filename,
            },
            {
                id: "added",
                label: "Added on",
                width: 100,
                sort: "added",
                hidden: true,
                cell: (t) => formatAdded(t.added_ns),
            },
            {
                id: "format",
                label: "Fmt",
                name: "Format",
                width: 48,
                hidden: true,
                cls: "muted",
                cell: (t) => extension(t.path),
            },
        ]
            .filter((c) => !exclude.includes(c.id))
            .sort((a, b) => rank(a) - rank(b)),
    });

    /** Double-click a cell: type the new value in place; Enter or leaving the box saves, Esc cancels. */
    function editCell(track, col, td) {
        if (td.querySelector("input.cell-edit")) return;
        const field = FIELDS.find((f) => f.key === col.edit);
        const old = formatValue(field, track.tags[field.key]);
        const input = h("input", { class: "cell-edit", type: "text", value: old, spellcheck: "false", title: field.list ? "Separate several with ;" : undefined });
        const shown = [...td.childNodes];
        td.classList.add("editing");
        td.replaceChildren(input);
        input.focus();
        input.select();
        let closed = false;
        const close = () => {
            closed = true;
            td.classList.remove("editing");
            td.replaceChildren(...shown);
        };
        const save = async () => {
            if (closed) return;
            const text = input.value;
            close();
            if (text.trim() === old.trim()) return;
            const targets = selection.has(track) && selection.size > 1 ? selection.tracks : [track];
            try {
                const patches = buildPatches(targets, { [field.key]: { text } });
                const cs = await api("/changesets", { method: "POST", body: { label: `${field.label}: ${targets.length === 1 ? trackLabelOf(track) : `${targets.length} songs`}`, patches } });
                const job = await finished(await api(`/changesets/${cs.id}/apply`, { method: "POST" }));
                const r = job.result ?? {};
                window.dispatchEvent(new Event("overture:changed"));
                window.dispatchEvent(new Event("overture:badges"));
                if (job.status !== "succeeded" || r.conflicts || r.failed) toast(`The change was not fully applied (changeset #${cs.id}): see Changes → Applied.`, true);
            } catch (err) {
                toast(err.message, true);
            }
        };
        input.addEventListener("keydown", (e) => {
            e.stopPropagation();
            if (e.key === "Enter") save();
            else if (e.key === "Escape") close();
        });
        input.addEventListener("blur", save);
        for (const ev of ["click", "dblclick", "mousedown", "contextmenu"]) input.addEventListener(ev, (e) => e.stopPropagation());
    }
    const trackLabelOf = (t) => t.title || filename(t);

    // Keyboard: arrows move the selection (Shift extends it), Space toggles the current row.
    let active = null;
    const onKey = (e) => {
        if (e.metaKey || e.ctrlKey || e.altKey) return;
        if (e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement || e.target instanceof HTMLTextAreaElement) return;
        const rows = g.rows();
        if (!rows.length) return;
        const last = rows.length - 1;
        const step = {
            ArrowDown: 1,
            ArrowUp: -1,
            PageDown: g.pageSize(),
            PageUp: -g.pageSize(),
        }[e.key];
        let next = null;
        if (step !== undefined) next = Math.max(0, Math.min(last, (active ?? (step > 0 ? -1 : last + 1)) + step));
        else if (e.key === "Home") next = 0;
        else if (e.key === "End") next = last;
        else if (e.key === " " && active != null) {
            e.preventDefault();
            selection.toggle(rows[active]);
            return;
        } else return;
        e.preventDefault();
        if (e.shiftKey && anchor != null) selection.replace(rangeBetween(anchor, next).map((i) => rows[i]));
        else {
            selection.replace([rows[next]]);
            anchor = next;
        }
        active = next;
        g.scrollToIndex(next);
    };
    document.addEventListener("keydown", onKey);

    const off = selection.on(() => g.refreshSelection());
    loadRoots().then(async () => {
        g.reload();
        if (selectId == null) return;
        // Arriving from a link to one song: select it so the editor opens on it.
        await g.loadAll(5000);
        const index = g.rows().findIndex((t) => t.id === selectId);
        if (index < 0) return;
        selection.replace([g.rows()[index]]);
        anchor = active = index;
        g.scrollToIndex(index);
    });
    return {
        el: g.el,
        reload: () => g.reload(),
        repaint: () => g.repaint(),
        selectAll: () => selection.add(g.rows()),
        destroy: () => {
            off();
            document.removeEventListener("keydown", onKey);
            g.destroy();
        },
    };
}
