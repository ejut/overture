import { api, qs } from "./api.js";
import { grid } from "./grid.js";
import { extension, rangeBetween, trackLabel } from "./logic.js";

/** Track table for the whole library, one album, or search results. */
export function tracksView({ albumKey, q, ids, sort = "path", dir = "asc" }, selection, toast) {
  let anchor = null;

  const MAX_SELECT_ALL = 20000;
  const g = grid({
    checkbox: true,
    footAction: {
      label: "Select all matching",
      onClick: async (grid) => {
        const n = await grid.loadAll(MAX_SELECT_ALL);
        selection.add(grid.rows());
        toast(n >= MAX_SELECT_ALL ? `Selected the first ${n.toLocaleString()} (the limit for one batch)` : `Selected ${n.toLocaleString()} tracks`);
      },
    },
    // Search results are ranked by relevance, so only the plain listing can be re-sorted.
    sort: q ? undefined : { key: sort, dir },
    onSort: q ? undefined : (key, d) => {
      const params = new URLSearchParams(location.hash.split("?")[1] ?? "");
      params.set("sort", key);
      params.set("dir", d);
      location.hash = `#/tracks?${params}`;
    },
    empty: q ? "No matches." : "No tracks yet. Press Scan to index the library.",
    isSelected: (t) => selection.has(t),
    onError: (err) => toast(err.message, true),
    fetch: async (cursor) => {
      if (q) {
        const found = await api(`/search${qs({ q, cursor, limit: 200 })}`);
        return { items: found.items, next: found.next_cursor };
      }
      const page = await api(`/tracks${qs({ cursor, limit: 200, album_key: albumKey, ids, sort, dir })}`);
      return { items: page.items, next: page.next_cursor };
    },
    onRow: (track, index, e) => {
      if (e.shiftKey && anchor != null) {
        selection.add(rangeBetween(anchor, index).map((i) => g.rows()[i]));
      } else if (e.metaKey || e.ctrlKey || e.target.type === "checkbox") {
        selection.toggle(track);
      } else {
        selection.replace([track]);
      }
      anchor = index;
    },
    columns: [
      { label: "#", width: "40px", cls: "num", sort: "track", cell: trackLabel },
      { label: "Title", width: "26%", sort: "title", cell: (t) => t.title || t.path.split("/").pop() },
      { label: "Artist", width: "20%", sort: "artist", cell: (t) => t.artist },
      { label: "Album", width: "22%", sort: "album", cell: (t) => t.album },
      { label: "Year", width: "46px", cell: (t) => (t.tags.date ?? "").slice(0, 4) },
      { label: "Genre", width: "12%", cell: (t) => t.tags.genres.join("; ") },
      { label: "Fmt", width: "42px", cls: "muted", cell: (t) => extension(t.path) },
    ],
  });

  const off = selection.on(() => g.refreshSelection());
  g.reload();
  return {
    el: g.el,
    reload: () => g.reload(),
    selectAll: () => selection.add(g.rows()),
    destroy: () => { off(); g.destroy(); },
  };
}
