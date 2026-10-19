import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { session } from "./session.js";
import { grid } from "./grid.js";

export function albumsView(toast, artistKey = null) {
  const g = grid({
    layoutKey: "albums",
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
        id: "cover", label: "", name: "Cover", width: 52,
        cell: (a) => (a.cover
          ? h("img", { class: "thumb", loading: "lazy", alt: "", src: `/api/albums/art${qs({ album_key: a.album_key, size: 64 })}` })
          : ""),
      },
      { id: "album", label: "Album", width: 300, cell: (a) => a.album || "(no album)" },
      { id: "artist", label: "Album artist", width: 220, cell: (a) => a.album_artist },
      { id: "tracks", label: "Tracks", width: 64, cls: "num", cell: (a) => a.track_count },
      { id: "folder", label: "Folder", width: 360, cls: "muted", cell: (a) => a.folder },
      {
        id: "match", label: "", name: "Match button", width: 80,
        cell: (a) => (session.canWrite
          ? h("button", { onclick: (e) => { e.stopPropagation(); location.hash = `#/match/${encodeURIComponent(a.album_key)}`; } }, "Match")
          : ""),
      },
    ],
  });
  g.reload();
  const info = h("div", { class: "chips muted" });
  if (artistKey) loadArtistInfo(artistKey, info);
  const chip = artistKey
    ? h("div", { class: "chips" },
      h("button", { title: "Show all albums", onclick: () => (location.hash = "#/albums") }, "Clear filter ✕"),
      h("button", { onclick: () => (location.hash = "#/artists") }, "← Artists"))
    : null;
  return { el: chip ? h("div", { class: "pane" }, chip, info, g.el) : g.el, reload: () => g.reload(), destroy: () => g.destroy() };
}

const LINK_LABELS = {
  "official homepage": "Website", wikipedia: "Wikipedia", wikidata: "Wikidata", discogs: "Discogs",
  bandcamp: "Bandcamp", allmusic: "AllMusic", "last.fm": "Last.fm", "social network": "Social", streaming: "Streaming",
};

/** One line from MusicBrainz about the artist (best effort: silent if it is not configured). */
async function loadArtistInfo(artistKey, box) {
  try {
    const a = await api(`/enrich/artist${qs({ artist_key: artistKey })}`);
    if (!a.found) return box.replaceChildren(`${a.name}: not found on MusicBrainz`);
    const years = a.begin ? `${a.begin}–${a.ended ? (a.end ?? "") : "present"}` : "";
    const facts = [a.type, a.area ?? a.country, years, a.disambiguation, a.genres.slice(0, 4).join(", ")].filter(Boolean);
    box.replaceChildren(
      h("strong", {}, a.name), facts.length ? ` — ${facts.join(" · ")} ` : " ",
      ...Object.entries(a.links).flatMap(([kind, url]) => [
        h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, LINK_LABELS[kind] ?? kind), " ",
      ]),
      h("a", { href: `https://musicbrainz.org/artist/${a.id}`, target: "_blank", rel: "noopener noreferrer" }, "MusicBrainz"),
    );
  } catch { /* not configured or offline: the albums are what matters */ }
}
