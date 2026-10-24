import { api, qs } from "./api.js";
import { filterBar, filterQuery, isFiltered } from "./filterbar.js";
import { h } from "./dom.js";
import { grid } from "./grid.js";
import { artistMenu } from "./menus.js";
import { icon } from "./icons.js";

/** Main artists with album and track counts; a row opens that artist's albums. */
export function artistsView(toast) {
    const g = grid({
        rowHeight: 40,
        empty: isFiltered() ? "No artists match the filter." : "No artists yet.",
        onError: (err) => toast(err.message, true),
        fetch: async (cursor) => {
            const page = await api(`/artists${qs({ cursor, limit: 200, ...filterQuery() })}`);
            return { items: page.items, next: page.next_cursor };
        },
        onRow: (artist) => {
            location.hash = `#/albums?artist=${encodeURIComponent(artist.artist_key)}`;
        },
        onContext: (artist) => artistMenu(artist, { toast }),
        columns: [
            {
                label: "Artist",
                width: "60%",
                cell: (a) => h("span", { class: "main" }, a.artist || "(no artist)"),
            },
            { label: "Albums", width: "90px", cls: "num", cell: (a) => a.album_count },
            { label: "Tracks", width: "90px", cls: "num", cell: (a) => a.track_count },
            { label: "", width: "36px", cls: "chev", cell: () => icon("chevron") },
        ],
    });
    g.reload();
    const bar = filterBar({ title: "Artists", onFind: () => g.reload() });
    return {
        el: h("div", { class: "pane" }, bar.el, g.el),
        reload: () => g.reload(),
        destroy: () => {
            bar.destroy();
            g.destroy();
        },
    };
}
