import { api, qs } from "./api.js";
import { grid } from "./grid.js";

export function albumsView(toast) {
  const g = grid({
    empty: "No albums yet.",
    onError: (err) => toast(err.message, true),
    fetch: async (cursor) => {
      const page = await api(`/albums${qs({ cursor, limit: 200 })}`);
      return { items: page.items, next: page.next_cursor };
    },
    onRow: (album) => {
      location.hash = `#/tracks?album=${encodeURIComponent(album.album_key)}`;
    },
    columns: [
      { label: "Album", width: "34%", cell: (a) => a.album || "(no album)" },
      { label: "Album artist", width: "26%", cell: (a) => a.album_artist },
      { label: "Tracks", width: "56px", cls: "num", cell: (a) => a.track_count },
      { label: "Folder", cls: "muted", cell: (a) => a.folder },
    ],
  });
  g.reload();
  return { el: g.el, reload: () => g.reload(), destroy: () => g.destroy() };
}
