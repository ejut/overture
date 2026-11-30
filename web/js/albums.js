import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { icon } from "./icons.js";
import { openMatch } from "./match.js";
import { session } from "./session.js";
import { filterBar, filterQuery, isFiltered } from "./filterbar.js";
import { cardWidth, getCovers } from "./density.js";
import { grid } from "./grid.js";
import { showContextMenu } from "./contextmenu.js";
import { albumMenu } from "./menus.js";
import { loadRoots, relativePath } from "./roots.js";

const LAYOUT_KEY = "overture.albumsLayout";
/** The layout chosen in this browser; until one is chosen, a list (the demo starts with the covers). */
const readLayout = () => {
    const fallback = session.demo ? "cards" : "list";
    try {
        const saved = localStorage.getItem(LAYOUT_KEY);
        return saved === "cards" || saved === "list" ? saved : fallback;
    } catch {
        return fallback;
    }
};

/** The albums as a wall of cards: cover, title, artist. Pages load as you scroll. */
function cardsView(toast) {
    const el = h("div", { class: "list" });
    const wall = h("div", { class: "album-cards" });
    const foot = h("div", { class: "foot" });
    el.append(wall, foot);
    let cursor = null;
    let done = false;
    let busy = false;
    let epoch = 0;

    const card = (a) => {
        const art = a.cover ? h("img", { class: "card-art", loading: "lazy", alt: "", src: `/api/albums/art${qs({ album_key: a.album_key, size: 256 })}` }) : h("div", { class: "card-art none" }, "♪");
        const c = h(
            "a",
            { class: "album-card", href: `#/album/${encodeURIComponent(a.album_key)}`, title: a.album || "" },
            art,
            h("div", { class: "card-title" }, a.album || "(no album)"),
            h("div", { class: "card-sub muted" }, a.album_artist || ""),
            h("div", { class: "card-sub muted" }, `${a.track_count} ${a.track_count === 1 ? "song" : "songs"}`),
        );
        c.addEventListener("contextmenu", (e) => {
            const items = albumMenu(a, { toast });
            if (!items?.length) return;
            e.preventDefault();
            showContextMenu(e.clientX, e.clientY, items);
        });
        return c;
    };

    async function more() {
        if (busy || done) return;
        busy = true;
        const mine = epoch;
        try {
            const page = await api(`/albums${qs({ cursor, limit: 100, ...filterQuery() })}`);
            if (mine !== epoch) return;
            wall.append(...page.items.map(card));
            cursor = page.next_cursor;
            done = !cursor;
            foot.textContent = done ? (wall.children.length ? `${wall.children.length} shown` : isFiltered() ? "No albums match the filter." : "No albums yet.") : "";
        } catch (err) {
            toast(err.message, true);
            done = true;
        } finally {
            busy = false;
        }
        fill();
    }
    // keep loading while the wall does not yet fill the screen
    const fill = () => {
        if (!done && !busy && el.scrollHeight - el.scrollTop - el.clientHeight < 400) more();
    };
    el.addEventListener("scroll", fill, { passive: true });
    const resize = new ResizeObserver(fill);
    resize.observe(el);

    const reload = () => {
        epoch++;
        cursor = null;
        done = false;
        busy = false;
        wall.replaceChildren();
        foot.textContent = "";
        more();
    };
    return { el, reload, destroy: () => resize.disconnect() };
}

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
    const cards = cardsView(toast);
    let layout = readLayout();
    const current = () => (layout === "cards" ? cards : g);
    const pane = h("div", { class: "pane" });
    const asTable = () => layout === "list"; // covers and row colours only apply to the table, not to the cards
    const bar = filterBar({ title: "Albums", onFind: () => current().reload(), covers: asTable, stripes: asTable });

    // List or cards, remembered in this browser
    const choice = h(
        "div",
        { class: "segmented layout-switch", role: "radiogroup", "aria-label": "Layout" },
        ...[
            ["list", "listview", "List"],
            ["cards", "cardview", "Cards"],
        ].map(([id, glyph, label]) => h("button", { type: "button", role: "radio", "data-layout": id, title: label, "aria-label": label, onclick: () => show(id) }, icon(glyph))),
    );
    // card width follows the size chosen in the list options (compact / normal / comfortable)
    const setSize = () => cards.el.style.setProperty("--card-w", `${cardWidth()}px`);
    setSize();
    window.addEventListener("overture:density", setSize);
    bar.el.querySelector(".spacer").after(choice);

    function show(next, remember = true) {
        layout = next;
        if (remember) {
            try {
                localStorage.setItem(LAYOUT_KEY, next);
            } catch {
                /* the choice just does not stick */
            }
        }
        for (const b of choice.children) {
            const on = b.dataset.layout === layout;
            b.classList.toggle("on", on);
            b.setAttribute("aria-checked", String(on));
        }
        pane.replaceChildren(bar.el, current().el);
        loadRoots().then(() => current().reload());
    }
    show(layout, false);
    return {
        el: pane,
        reload: () => current().reload(),
        repaint: () => g.repaint?.(),
        destroy: () => {
            bar.destroy();
            g.destroy();
            cards.destroy();
            window.removeEventListener("overture:density", setSize);
        },
    };
}
