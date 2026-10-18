import { api, qs } from "./api.js";
import { grid } from "./grid.js";
import { extension, rangeBetween, trackLabel } from "./logic.js";

const SEARCH_LIMIT = 500;

/** Track table for the whole library, one album, or search results. */
export function tracksView({ albumKey, q, ids }, selection, toast) {
  let anchor = null;

  const g = grid({
    checkbox: true,
    empty: q ? "No matches." : "No tracks yet. Press Scan to index the library.",
    isSelected: (t) => selection.has(t),
    onError: (err) => toast(err.message, true),
    fetch: async (cursor) => {
      if (q) {
        const items = await api(`/search${qs({ q, limit: SEARCH_LIMIT })}`);
        return { items, next: null };
      }
      const page = await api(`/tracks${qs({ cursor, limit: 200, album_key: albumKey, ids })}`);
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
      { label: "#", width: "40px", cls: "num", cell: trackLabel },
      { label: "Title", width: "26%", cell: (t) => t.title || t.path.split("/").pop() },
      { label: "Artist", width: "20%", cell: (t) => t.artist },
      { label: "Album", width: "22%", cell: (t) => t.album },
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
