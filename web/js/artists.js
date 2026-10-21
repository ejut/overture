import { api, qs } from "./api.js";
import { filterBar, filterQuery, isFiltered } from "./filterbar.js";
import { h } from "./dom.js";
import { grid } from "./grid.js";
import { icon } from "./icons.js";

/** A round tile with the artist's initial, in a colour that is the same every time for the same name. */
function avatar(name) {
    const text = (name || "?").trim();
    let hue = 0;
    for (const ch of text) hue = (hue * 31 + ch.codePointAt(0)) % 360;
    return h("span", { class: "avatar", style: `--hue:${hue}` }, [...text][0].toUpperCase());
}

/** Main artists with album and track counts; a row opens that artist's albums. */
export function artistsView(toast) {
    const g = grid({
        rowHeight: 52,
        empty: isFiltered() ? "No artists match the filter." : "No artists yet.",
        onError: (err) => toast(err.message, true),
        fetch: async (cursor) => {
            const page = await api(`/artists${qs({ cursor, limit: 200, ...filterQuery() })}`);
            return { items: page.items, next: page.next_cursor };
        },
        onRow: (artist) => {
            location.hash = `#/albums?artist=${encodeURIComponent(artist.artist_key)}`;
        },
        columns: [
            {
                label: "Artist",
                width: "60%",
                cell: (a) => h("div", { class: "with-avatar" }, avatar(a.artist), h("span", { class: "main" }, a.artist || "(no artist)")),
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
