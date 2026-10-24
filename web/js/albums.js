import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { openMatch } from "./match.js";
import { session } from "./session.js";
import { filterBar, filterQuery, isFiltered } from "./filterbar.js";
import { grid } from "./grid.js";
import { albumMenu } from "./menus.js";
import { loadRoots, relativePath } from "./roots.js";

export function albumsView(toast) {
    const g = grid({
        layoutKey: "albums",
        rowHeight: 56,
        empty: isFiltered() ? "No albums match the filter." : "No albums yet.",
        onError: (err) => toast(err.message, true),
        fetch: async (cursor) => {
            const page = await api(`/albums${qs({ cursor, limit: 200, ...filterQuery() })}`);
            return { items: page.items, next: page.next_cursor };
        },
        onRow: (album) => {
            location.hash = `#/album/${encodeURIComponent(album.album_key)}`;
        },
        onContext: (album) => albumMenu(album, { toast }),
        columns: [
            {
                label: "",
                name: "Album art",
                width: 64,
                cell: (a) =>
                    a.cover
                        ? h("img", {
                              class: "thumb art",
                              loading: "lazy",
                              alt: "",
                              src: `/api/albums/art${qs({ album_key: a.album_key, size: 128 })}`,
                          })
                        : h("div", { class: "thumb art none" }, "♪"),
            },
            {
                label: "Album",
                width: 380,
                cell: (a) => h("div", { class: "two-line" }, h("div", { class: "main" }, a.album || "(no album)"), h("div", { class: "sub muted" }, a.album_artist || "")),
            },
            { label: "Tracks", width: 80, cls: "num", cell: (a) => a.track_count },
            { label: "Folder", width: 340, cls: "muted", cell: (a) => relativePath(a.folder) },
            {
                label: "",
                name: "Match button",
                width: 110,
                cell: (a) =>
                    session.canWrite
                        ? h(
                              "button",
                              {
                                  class: "row-action",
                                  onclick: (e) => {
                                      e.stopPropagation();
                                      openMatch(a.album_key, { toast });
                                  },
                              },
                              "Match",
                          )
                        : "",
            },
        ],
    });
    loadRoots().then(() => g.reload());
    const bar = filterBar({ title: "Albums", onFind: () => g.reload() });
    return {
        el: h("div", { class: "pane" }, bar.el, g.el),
        reload: () => g.reload(),
        destroy: () => {
            bar.destroy();
            g.destroy();
        },
    };
}
