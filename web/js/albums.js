import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { session } from "./session.js";
import { grid } from "./grid.js";

export function albumsView(toast, artistKey = null) {
  const g = grid({
    rowHeight: 40,
    empty: "No albums yet.",
    onError: (err) => toast(err.message, true),
    fetch: async (cursor) => {
      const page = await api(`/albums${qs({ cursor, limit: 200, artist_key: artistKey })}`);
      return { items: page.items, next: page.next_cursor };
    },
    onRow: (album) => {
      location.hash = `#/tracks?album=${encodeURIComponent(album.album_key)}`;
    },
    columns: [
      {
        label: "", width: "44px",
        cell: (a) => (a.cover
          ? h("img", { class: "thumb", loading: "lazy", alt: "", src: `/api/albums/art${qs({ album_key: a.album_key, size: 64 })}` })
          : ""),
      },
      { label: "Album", width: "34%", cell: (a) => a.album || "(no album)" },
      { label: "Album artist", width: "26%", cell: (a) => a.album_artist },
      { label: "Tracks", width: "56px", cls: "num", cell: (a) => a.track_count },
      { label: "Folder", cls: "muted", cell: (a) => a.folder },
      {
        label: "", width: "70px",
        cell: (a) => (session.canWrite
          ? h("button", { onclick: (e) => { e.stopPropagation(); location.hash = `#/match/${encodeURIComponent(a.album_key)}`; } }, "Match")
          : ""),
      },
    ],
  });
  g.reload();
  const chip = artistKey
    ? h("div", { class: "chips" },
      h("button", { title: "Show all albums", onclick: () => (location.hash = "#/albums") }, "Clear filter ✕"),
      h("button", { onclick: () => (location.hash = "#/artists") }, "← Artists"))
    : null;
  return { el: chip ? h("div", { class: "pane" }, chip, g.el) : g.el, reload: () => g.reload(), destroy: () => g.destroy() };
}
