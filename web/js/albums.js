import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { openMatch } from "./match.js";
import { session } from "./session.js";
import { filterBar, filterQuery, isFiltered } from "./filterbar.js";
import { grid } from "./grid.js";
import { loadRoots, relativePath } from "./roots.js";

export function albumsView(toast) {
    const g = grid({
        rowHeight: 40,
        empty: isFiltered() ? "No albums match the filter." : "No albums yet.",
        onError: (err) => toast(err.message, true),
        fetch: async (cursor) => {
            const page = await api(`/albums${qs({ cursor, limit: 200, ...filterQuery() })}`);
            return { items: page.items, next: page.next_cursor };
        },
        onRow: (album) => {
            location.hash = `#/album/${encodeURIComponent(album.album_key)}`;
        },
        columns: [
            {
                label: "",
                width: "44px",
                cell: (a) =>
                    a.cover
                        ? h("img", {
                              class: "thumb",
                              loading: "lazy",
                              alt: "",
                              src: `/api/albums/art${qs({ album_key: a.album_key, size: 64 })}`,
                          })
                        : "",
            },
            { label: "Album", width: "34%", cell: (a) => a.album || "(no album)" },
            { label: "Album artist", width: "26%", cell: (a) => a.album_artist },
            {
                label: "Tracks",
                width: "56px",
                cls: "num",
                cell: (a) => a.track_count,
            },
            { label: "Folder", cls: "muted", cell: (a) => relativePath(a.folder) },
            {
                label: "",
                width: "70px",
                cell: (a) =>
                    session.canWrite
                        ? h(
                              "button",
                              {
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
