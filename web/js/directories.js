import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { filterBar, filterQuery, isFiltered, withFilters } from "./filterbar.js";
import { icon } from "./icons.js";
import { ancestors, buildTree } from "./logic.js";
import { tracksView } from "./tracks.js";

/** Browse the library by folder: a tree on the left, the tracks of the chosen folder (and what is below it) on the right. */
export function directoriesView({ path, sort, dir }, selection, toast) {
    const tree = h("div", { class: "tree", role: "tree" });
    const right = h("div", { class: "tree-tracks" }, h("div", { class: "empty" }, "Choose a folder."));
    const bar = filterBar({ title: "Directories", onFind: () => reload() });
    const el = h("div", { class: "pane" }, bar.el, h("div", { class: "tree-split" }, tree, right));
    let tracks = null;
    let current = path || null;
    let nodes = [];
    const open = new Set(current ? ancestors(current) : []);

    function show(folder) {
        // the order may have been changed since this view was made (the tracks re-sort in place)
        const now = new URLSearchParams(location.hash.split("?")[1] ?? "");
        sort = now.get("sort") ?? sort;
        dir = now.get("dir") ?? dir;
        current = folder;
        history.replaceState(null, "", `#/directories?${withFilters(new URLSearchParams({ path: folder, sort, dir }))}`);
        tracks?.destroy();
        selection.clear();
        tracks = tracksView({ folder, route: "directories", layoutKey: "directories", exclude: ["path", "filename"], sort, dir }, selection, toast);
        right.replaceChildren(tracks.el);
        draw();
    }

    function row(n, depth) {
        const isOpen = open.has(n.path);
        const toggle = n.children.length
            ? h(
                  "button",
                  {
                      class: `twist${isOpen ? " open" : ""}`,
                      "aria-label": isOpen ? "Collapse" : "Expand",
                      onclick: (e) => {
                          e.stopPropagation();
                          isOpen ? open.delete(n.path) : open.add(n.path);
                          draw();
                      },
                  },
                  icon("chevron"),
              )
            : h("span", { class: "twist" });
        const item = h(
            "div",
            {
                class: `node${n.path === current ? " active" : ""}`,
                style: `padding-left:${depth * 14 + 2}px`,
                role: "treeitem",
                title: n.path,
                // The first click redraws the tree, so a "dblclick" event would miss its target: use the click count.
                onclick: (e) => {
                    if (e.detail >= 2 && n.children.length) {
                        isOpen ? open.delete(n.path) : open.add(n.path);
                        draw();
                    } else if (n.path !== current) show(n.path);
                },
            },
            toggle,
            h("span", { class: "folder-ico" }, icon("directories")),
            h("span", { class: "name" }, n.name),
            h("span", { class: "count" }, n.count.toLocaleString()),
        );
        return [item, ...(isOpen ? n.children.flatMap((c) => row(c, depth + 1)) : [])];
    }

    // A lone library root is not worth a row of its own: show what is inside it.
    const shown = () => (nodes.length === 1 && !nodes[0].own ? nodes[0].children : nodes);

    function draw() {
        tree.replaceChildren(...shown().flatMap((n) => row(n, 0)));
        tree.querySelector(".node.active")?.scrollIntoView({ block: "nearest" });
    }

    async function load() {
        try {
            const body = await api(`/folders${qs(filterQuery())}`);
            nodes = buildTree(body.roots, body.folders);
            for (const n of nodes) if (current && (current === n.path || current.startsWith(n.path + "/"))) open.add(n.path);
            if (!nodes.length) tree.replaceChildren(h("div", { class: "empty" }, isFiltered() ? "No folders hold tracks that match the filter." : "No folders yet. Press Scan to index the library."));
            else draw();
            if (current && !tracks) show(current);
        } catch (err) {
            toast(err.message, true);
        }
    }

    function reload() {
        tracks?.reload();
        load();
    }

    load();
    return {
        el,
        reload,
        repaint: () => tracks?.repaint(),
        selectAll: () => tracks?.selectAll(),
        destroy: () => {
            bar.destroy();
            tracks?.destroy();
        },
    };
}
