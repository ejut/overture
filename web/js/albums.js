import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { openMatch } from "./match.js";
import { session } from "./session.js";
import { filterBar, filterQuery, isFiltered } from "./filterbar.js";
import { getCovers } from "./density.js";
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
        // album covers: the leftmost column, switched in the list options like in the song list
        lead: {
            enabled: getCovers,
            width: (rowH) => rowH + 10,
            cell: (a) =>
                a.cover
                    ? h("img", { class: "thumb art fit", loading: "lazy", alt: "", src: `/api/albums/art${qs({ album_key: a.album_key, size: 128 })}` })
                    : h("div", { class: "thumb art fit none" }, "♪"),
        },
        columns: [
            {
                label: "Album",
                width: 380,
                cell: (a) => h("div", { class: "two-line" }, h("div", { class: "main" }, a.album || "(no album)"), h("div", { class: "sub muted" }, a.album_artist || "")),
            },
            { label: "Tracks", width: 80, cls: "num", cell: (a) => a.track_count },
            {
                label: "Folder",
                width: 340,
                cls: "muted folder-cell",
                cell: (a) =>
                    h(
                        "div",
                        { class: "folder-line" },
                        h("span", { class: "folder-text" }, relativePath(a.folder)),
                        // shown when the row is hovered or selected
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
                            : null,
                    ),
            },
        ],
    });
    loadRoots().then(() => g.reload());
    const bar = filterBar({ title: "Albums", onFind: () => g.reload(), covers: true });
    return {
        el: h("div", { class: "pane" }, bar.el, g.el),
        reload: () => g.reload(),
        destroy: () => {
            bar.destroy();
            g.destroy();
        },
    };
}
