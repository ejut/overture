import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { filterBar, filterQuery, isFiltered, withFilters } from "./filterbar.js";
import { copyText, showContextMenu } from "./contextmenu.js";
import { icon } from "./icons.js";
import { selectTracks } from "./menus.js";
import { ancestors, buildTree } from "./logic.js";
import { loadRoots, relativePath } from "./roots.js";
import { tracksView } from "./tracks.js";

/** Browse the library by folder: a tree on the left, the tracks of the chosen folder (and what is below it) on the right. */
export function directoriesView({ path, sort, dir }, selection, toast) {
    const tree = h("div", { class: "tree", role: "tree" });
    const right = h("div", { class: "tree-tracks" });
    const bar = filterBar({ title: "Directories", onFind: () => reload(), editor: true, covers: true });
    const folderIcon = h("span", { class: "folder-ico" }, icon("directories"));
    const crumbs = h("div", { class: "crumbs" });
    const treeHead = h(
        "div",
        { class: "tree-head" },
        h("strong", {}, "Folders"),
        h("span", { class: "spacer" }),
        h("button", { class: "tree-tool", title: "Expand every folder", onclick: () => setAll(true) }, "Expand"),
        h("button", { class: "tree-tool", title: "Collapse every folder", onclick: () => setAll(false) }, "Collapse"),
    );
    const pane = h("div", { class: "tree-pane" }, treeHead, tree);
    const splitter = h("div", { class: "splitter", role: "separator", "aria-orientation": "vertical", title: "Drag to resize" });
    const el = h("div", { class: "pane" }, bar.el, h("div", { class: "tree-split" }, pane, splitter, right));
    const WIDTH_KEY = "overture.treeWidth";
    try {
        const saved = Number(localStorage.getItem(WIDTH_KEY));
        if (saved >= 180 && saved <= 700) pane.style.width = `${saved}px`;
    } catch {
        /* the default width */
    }
    splitter.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        splitter.setPointerCapture(e.pointerId);
        const startX = e.clientX;
        const startW = pane.offsetWidth;
        const move = (ev) => (pane.style.width = `${Math.max(180, Math.min(700, startW + ev.clientX - startX))}px`);
        const up = () => {
            splitter.removeEventListener("pointermove", move);
            splitter.removeEventListener("pointerup", up);
            try {
                localStorage.setItem(WIDTH_KEY, String(pane.offsetWidth));
            } catch {
                /* the width just does not stick */
            }
        };
        splitter.addEventListener("pointermove", move);
        splitter.addEventListener("pointerup", up);
    });
    const placeholder = () =>
        h(
            "section",
            { class: "panel empty-state dir-empty" },
            h("div", { class: "empty-icon" }, icon("directories")),
            h("strong", {}, "Choose a folder"),
            h("div", { class: "muted" }, "Pick one in the tree to list its tracks, including everything below it."),
        );
    right.replaceChildren(placeholder());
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
        for (const a of ancestors(folder)) open.add(a);
        drawCrumbs();
        right.replaceChildren(h("div", { class: "dir-head" }, folderIcon, crumbs, h("span", { class: "spacer" }), countPill), tracks.el);
        draw(true);
    }

    const countPill = h("span", { class: "count-pill" });
    const find = (list, path) => {
        for (const n of list) {
            if (n.path === path) return n;
            const hit = find(n.children, path);
            if (hit) return hit;
        }
        return null;
    };

    /** The chosen folder as a path of links, each opening that folder (the library folder itself is left out). */
    function drawCrumbs() {
        const rel = relativePath(current);
        const base = rel ? current.slice(0, current.length - rel.length - 1) : current.split("/").slice(0, -1).join("/");
        const parts = rel ? rel.split("/") : [current.split("/").pop()];
        let at = base;
        crumbs.replaceChildren(
            ...parts.flatMap((part, i) => {
                at = rel ? `${at}/${part}` : current;
                const target = at;
                const last = i === parts.length - 1;
                return [i ? h("span", { class: "sep" }, icon("chevron")) : null, last ? h("strong", {}, part) : h("button", { class: "crumb-link", onclick: () => show(target) }, part)].filter(
                    Boolean,
                );
            }),
        );
        const n = find(nodes, current);
        countPill.textContent = n ? `${n.count.toLocaleString()} track${n.count === 1 ? "" : "s"}` : "";
    }

    function setAll(on) {
        open.clear();
        if (on) {
            const walk = (list) => list.forEach((n) => (n.children.length && open.add(n.path), walk(n.children)));
            walk(nodes);
        } else for (const a of current ? ancestors(current) : []) open.add(a); // keep the chosen folder in view
        draw();
    }

    /** Right-click menu of a folder in the tree. */
    function nodeMenu(n) {
        const below = (node) => [node, ...node.children.flatMap(below)];
        const inside = below(n).filter((x) => x.children.length);
        return [
            n.path !== current ? { label: "Open folder", onclick: () => show(n.path) } : null,
            n.children.length ? { label: open.has(n.path) ? "Collapse" : "Expand", onclick: () => (open.has(n.path) ? open.delete(n.path) : open.add(n.path), draw()) } : null,
            inside.length ? { label: "Expand everything inside", onclick: () => (inside.forEach((x) => open.add(x.path)), draw()) } : null,
            inside.some((x) => open.has(x.path)) ? { label: "Collapse everything inside", onclick: () => (inside.forEach((x) => open.delete(x.path)), draw()) } : null,
            "-",
            { label: `Select all ${n.count.toLocaleString()} song${n.count === 1 ? "" : "s"}`, onclick: () => selectTracks({ folder: n.path, recursive: true }, selection, toast, n.name) },
            "-",
            { label: "Copy folder path", onclick: async () => toast((await copyText(n.path)) ? "Copied the folder path" : "Could not copy to the clipboard", false) },
        ];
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
                oncontextmenu: (e) => {
                    e.preventDefault();
                    showContextMenu(e.clientX, e.clientY, nodeMenu(n));
                },
                class: `node${n.path === current ? " active" : ""}`,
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
            ...Array.from({ length: depth }, () => h("span", { class: "guide" })),
            toggle,
            h("span", { class: "folder-ico" }, icon("directories")),
            h("span", { class: "name" }, n.name),
            h("span", { class: "count" }, n.count.toLocaleString()),
        );
        return [item, ...(isOpen ? n.children.flatMap((c) => row(c, depth + 1)) : [])];
    }

    // A lone library root is not worth a row of its own: show what is inside it.
    const shown = () => (nodes.length === 1 && !nodes[0].own ? nodes[0].children : nodes);

    /** Redraw the tree in place; `reveal` also scrolls the chosen folder into view (not wanted when merely expanding another one). */
    function draw(reveal = false) {
        const top = tree.scrollTop; // redrawing must not send the tree back to the top
        tree.replaceChildren(...shown().flatMap((n) => row(n, 0)));
        tree.scrollTop = top;
        if (reveal) tree.querySelector(".node.active")?.scrollIntoView({ block: "nearest" });
    }

    async function load() {
        try {
            const body = await api(`/folders${qs(filterQuery())}`);
            nodes = buildTree(body.roots, body.folders);
            for (const n of nodes) if (current && (current === n.path || current.startsWith(n.path + "/"))) open.add(n.path);
            if (!nodes.length) tree.replaceChildren(h("div", { class: "empty" }, isFiltered() ? "No folders hold tracks that match the filter." : "No folders yet. Press Scan to index the library."));
            else draw(true);
            if (current && !tracks) show(current);
            else if (current) drawCrumbs();
        } catch (err) {
            toast(err.message, true);
        }
    }

    function reload() {
        tracks?.reload();
        load();
    }

    loadRoots().then(load);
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
