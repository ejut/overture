import { api, qs } from "./api.js";
import { grid } from "./grid.js";

/** Main artists with album and track counts; a row opens that artist's albums. */
export function artistsView(toast) {
    const g = grid({
        rowHeight: 32,
        empty: "No artists yet.",
        onError: (err) => toast(err.message, true),
        fetch: async (cursor) => {
            const page = await api(`/artists${qs({ cursor, limit: 200 })}`);
            return { items: page.items, next: page.next_cursor };
        },
        onRow: (artist) => {
            location.hash = `#/albums?artist=${encodeURIComponent(artist.artist_key)}`;
        },
        columns: [
            { label: "Artist", width: "60%", cell: (a) => a.artist || "(no artist)" },
            {
                label: "Albums",
                width: "80px",
                cls: "num",
                cell: (a) => a.album_count,
            },
            {
                label: "Tracks",
                width: "80px",
                cls: "num",
                cell: (a) => a.track_count,
            },
        ],
    });
    g.reload();
    return { el: g.el, reload: () => g.reload(), destroy: () => g.destroy() };
}
