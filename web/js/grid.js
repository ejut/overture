import { h } from "./dom.js";
import { showContextMenu } from "./contextmenu.js";
import { moveColumn, resolveLayout, setVisible, setWidth } from "./columns.js";

/**
 * A virtualized table fed by keyset-paginated pages.
 *
 * Rows are kept in memory, but only the ones near the viewport exist in the DOM (spacer rows
 * stand in for the rest), so scrolling through tens of thousands of tracks stays cheap. More
 * pages are fetched as the viewport nears the end of what has been loaded. This relies on
 * every row having the same height, which it measures from the first rendered row: cells must
 * not wrap.
 *
 *   columns:  [{id, label, name?, width (px), hidden?, cls, sort, cell(row, index) -> string|Node}]
 *             Users can reorder (drag a header), resize (drag its right edge) and show/hide
 *             columns (right-click a header); the layout is kept in
 *             localStorage under `layoutKey`.
 *   fetch:    (cursor) -> Promise<{items, next}>   (next null when exhausted)
 *   onRow:    (row, index, event) -> void, makes rows clickable
 *   onEdit:    (row, column, td, event) -> void, on double-click of a cell whose column sets `edit`
 *   onContext: (row, index, event) -> menu items | null, shown on right-click (see contextmenu.js)
 *   layoutKey: storage key for this list's column layout (omit to not persist)
 *   rowHeight: px, the same for every row (default 22)
 *   lead:     {enabled(), width, cell(row)} an optional leftmost column that is not part of the layout; `width` is px or
 *             a function of the row height; rows get a `--row-h` variable so its content can fit the height
 *             (it cannot be moved, resized or hidden from the header); `enabled()` switches it on and off
 *   footAction: {label, onClick(grid)} shown under the rows while more pages remain
 *   isSelected: (row) -> bool, drives the row highlight; call refreshSelection() on change
 *   sort/onSort: {key, dir} currently applied, and a callback (key, dir) when a header whose
 *             column has a `sort` key is clicked (the caller reloads with the new order)
 */
const OVERSCAN = 30; // rows rendered beyond each edge of the viewport
const PREFETCH = 120; // start loading the next page when this close to the end of the loaded rows

import { rowExtra } from "./density.js";

export function grid({ columns: defs, fetch, onRow, layoutKey, isSelected = () => false, empty, onError, sort, onSort, rowHeight = 22, footAction, onContext, onEdit, lead }) {
    let rows = [];
    let cursor = null;
    let done = false;
    let loading = false;
    let generation = 0;
    let keepScroll = false; // a reload that should leave the scroll position alone (re-sorting)
    let replacing = false; // a reload is fetching: the old rows stay on screen until the new first page arrives
    let rowH = 0; // measured
    let range = { start: 0, end: 0 };
    const rendered = new Map(); // row index -> <tr> currently in the DOM

    const rowPx = () => rowHeight + rowExtra(); // the height of a row, in pixels
    const columns = defs.map((c, i) => ({ id: String(i), ...c }));
    const customizable = Boolean(layoutKey); // other lists keep fixed columns, with no drag/resize/menu
    const storeKey = layoutKey ? `overture.columns.${layoutKey}` : null;
    let layout = resolveLayout(columns, load());
    let cols = []; // visible columns, in order
    let dragging = null; // id of the column being dragged
    let resizedAt = 0; // timestamp of the last resize, to swallow the click that ends it

    function load() {
        try {
            return storeKey ? JSON.parse(localStorage.getItem(storeKey)) : null;
        } catch {
            return null;
        }
    }
    function save() {
        try {
            if (storeKey) localStorage.setItem(storeKey, JSON.stringify(layout));
        } catch {
            /* storage unavailable: the layout just does not persist */
        }
    }

    const arrow = (c) => (sort && c.sort === sort.key ? (sort.dir === "desc" ? " ▼" : " ▲") : "");
    const headCell = (c, i) => {
        const sortable = c.sort && onSort;
        const next = sort && sort.key === c.sort && sort.dir === "asc" ? "desc" : "asc";
        const grip = h("span", { class: "grip", title: "Drag to resize, double-click to fit" });
        grip.addEventListener("mousedown", (e) => startResize(e, c, th));
        const th = h(
            "th",
            {
                class: `${c.cls ?? ""} ${sortable ? "sortable" : ""}`,
                title: sortable ? `Sort by ${c.label}` : undefined,
                draggable: customizable && !c.lead ? "true" : undefined,
            },
            c.label,
            arrow(c),
            customizable && !c.lead ? grip : null,
        );
        th.addEventListener("click", () => {
            if (sortable && Date.now() - resizedAt > 300) onSort(c.sort, next);
        });
        if (!customizable || c.lead) return th;
        th.addEventListener("dragstart", (e) => {
            dragging = c.id;
            e.dataTransfer.effectAllowed = "move";
            e.dataTransfer.setData("text/plain", c.id);
        });
        th.addEventListener("dragend", () => {
            dragging = null;
            for (const t of thead.querySelectorAll("th")) t.classList.remove("drop-before", "drop-after");
        });
        th.addEventListener("dragover", (e) => {
            if (!dragging || dragging === c.id) return;
            e.preventDefault();
            const after = e.offsetX > th.offsetWidth / 2;
            th.classList.toggle("drop-after", after);
            th.classList.toggle("drop-before", !after);
        });
        th.addEventListener("dragleave", () => th.classList.remove("drop-before", "drop-after"));
        th.addEventListener("drop", (e) => {
            if (!dragging) return;
            e.preventDefault();
            const after = th.classList.contains("drop-after");
            const target = after ? (cols[i + 1]?.id ?? null) : c.id;
            layout = moveColumn(layout, dragging, target);
            dragging = null;
            relayout();
        });
        th.addEventListener("contextmenu", (e) => {
            e.preventDefault();
            openMenu(e.clientX, e.clientY);
        });
        return th;
    };

    /** Width that shows the header and every loaded value of a column in full (the double-click on a resize handle). */
    function fitColumn(c, th) {
        const ctx = document.createElement("canvas").getContext("2d");
        const td = tbody.querySelector("td:not([colspan])");
        const font = (el) => {
            const st = getComputedStyle(el);
            return `${st.fontWeight} ${st.fontSize} ${st.fontFamily}`;
        };
        ctx.font = td ? font(td) : font(th);
        let widest = 0;
        rows.forEach((row, i) => {
            const v = c.cell(row, i);
            const text = typeof v === "string" ? v : (v?.textContent ?? "");
            widest = Math.max(widest, ctx.measureText(text).width);
        });
        ctx.font = font(th);
        const st = getComputedStyle(th);
        const label = st.textTransform === "uppercase" ? c.label.toUpperCase() : c.label;
        const head = ctx.measureText(label).width + (parseFloat(st.letterSpacing) || 0) * label.length + (c.sort ? 14 : 0);
        const width = Math.ceil(Math.max(widest, head)) + 20; // cell padding and the resize handle
        layout = setWidth(layout, c.id, Math.min(640, Math.max(40, width)));
        resizedAt = Date.now();
        save();
        relayout();
    }

    function startResize(e, c, th) {
        e.preventDefault();
        e.stopPropagation();
        if (e.detail >= 2) return fitColumn(c, th);
        th.draggable = false;
        const startX = e.clientX;
        const startW = th.offsetWidth;
        const col = colgroup.children[cols.indexOf(c)];
        let width = startW;
        const move = (ev) => {
            width = Math.max(40, startW + ev.clientX - startX);
            col.style.width = `${width}px`;
            table.style.width = `${tableWidth(c.id, width)}px`;
        };
        const up = () => {
            document.removeEventListener("mousemove", move);
            document.removeEventListener("mouseup", up);
            th.draggable = true;
            resizedAt = Date.now();
            layout = setWidth(layout, c.id, width);
            save();
            relayout();
        };
        document.addEventListener("mousemove", move);
        document.addEventListener("mouseup", up);
    }

    const tableWidth = (id, width) => cols.reduce((sum, c) => sum + (c.id === id ? width : c.width), 0);

    /** Stretch the last column over the room left at the right of a narrow table. Only on screen: the saved width stays. */
    function fillWidth() {
        if (!customizable || !cols.length) return;
        const total = tableWidth(null, 0);
        const room = Math.max(0, el.clientWidth - total);
        const last = cols[cols.length - 1];
        if (typeof last.width !== "number") return;
        colgroup.lastElementChild.style.width = `${last.width + room}px`;
        table.style.width = `${total + room}px`;
    }

    const thead = h("thead");
    const colgroup = h("colgroup");
    const tbody = h("tbody");
    const table = h("table", { class: "grid" }, colgroup, thead, tbody);

    /** Rebuild header and column widths from `layout`, and repaint the rows. */
    function relayout(persist = true) {
        const byId = new Map(columns.map((d) => [d.id, d]));
        cols = [
            ...(lead?.enabled() ? [{ id: "__lead", label: "", cls: "lead", width: typeof lead.width === "function" ? lead.width(rowPx()) : lead.width, cell: lead.cell, lead: true }] : []),
            ...layout.filter((l) => l.visible).map((l) => ({ ...byId.get(l.id), width: l.width })),
        ];
        colgroup.replaceChildren(
            ...cols.map((c) =>
                h("col", {
                    style: `width:${typeof c.width === "number" ? `${c.width}px` : (c.width ?? "auto")}`,
                }),
            ),
        );
        table.style.width = customizable ? `${tableWidth(null, 0)}px` : "100%";
        // exactly the sum of the column widths: a wider table would stretch every column (the covers column and its neighbours drift apart, and dragging a header edge jumps)
        table.style.minWidth = customizable ? "0" : "";
        thead.replaceChildren(h("tr", {}, ...cols.map(headCell)));
        fillWidth();
        if (persist) save();
        if (rowH) paint(true);
    }

    let menu = null;
    function closeMenu() {
        menu?.remove();
        menu = null;
        document.removeEventListener("mousedown", outside, true);
        document.removeEventListener("keydown", escape, true);
    }
    const outside = (e) => {
        if (menu && !menu.contains(e.target)) closeMenu();
    };
    const escape = (e) => {
        if (e.key === "Escape") closeMenu();
    };
    function openMenu(x, y) {
        closeMenu();
        const byId = new Map(columns.map((d) => [d.id, d]));
        const only = layout.filter((l) => l.visible).length <= 1;
        menu = h(
            "div",
            { class: "col-popup" },
            ...layout.map((l) => {
                const d = byId.get(l.id);
                const box = h("input", {
                    type: "checkbox",
                    checked: l.visible,
                    disabled: only && l.visible,
                });
                box.addEventListener("change", () => {
                    layout = setVisible(layout, l.id, box.checked);
                    relayout();
                    openMenu(x, y);
                });
                return h("label", {}, box, " ", d.name ?? (d.label || d.id));
            }),
            h(
                "button",
                {
                    onclick: () => {
                        layout = resolveLayout(columns, null);
                        relayout();
                        openMenu(x, y);
                    },
                },
                "Reset columns",
            ),
        );
        document.body.append(menu);
        menu.style.left = `${Math.max(0, Math.min(x, innerWidth - menu.offsetWidth - 4))}px`;
        menu.style.top = `${Math.max(0, Math.min(y, innerHeight - menu.offsetHeight - 4))}px`;
        document.addEventListener("mousedown", outside, true);
        document.addEventListener("keydown", escape, true);
    }

    const foot = h("div", { class: "foot" });
    const el = h("div", { class: "list" }, table, foot);
    relayout(false);
    const resized = new ResizeObserver(() => fillWidth()); // the window, sidebar or edit panel changed size
    resized.observe(el);

    const spacer = (height) => h("tr", { class: "spacer", "aria-hidden": "true", style: `height:${height}px` }, h("td", { colspan: cols.length, style: "padding:0;border:0" }));

    function renderRow(row, index) {
        const cells = cols.map((c) => h("td", { class: c.cls }, c.cell(row, index)));
        const tr = h(
            "tr",
            {
                class: `${onRow ? "clickable" : ""} ${isSelected(row) ? "sel" : ""}`,
                style: `height:${rowPx()}px;--row-h:${rowPx()}px`,
            },
            ...cells,
        );
        if (onRow) tr.addEventListener("click", (e) => onRow(row, index, e));
        if (onEdit)
            tr.addEventListener("dblclick", (e) => {
                const td = e.target.closest?.("td");
                const col = cols[[...tr.children].indexOf(td)];
                if (col?.edit) onEdit(row, col, td, e);
            });
        if (onContext)
            tr.addEventListener("contextmenu", (e) => {
                const items = onContext(row, index, e);
                if (!items?.length) return;
                e.preventDefault();
                showContextMenu(e.clientX, e.clientY, items);
            });
        return tr;
    }

    /** Which row indexes are on screen right now. */
    function visible() {
        const headH = thead.offsetHeight;
        const top = Math.max(0, el.scrollTop - headH);
        const first = Math.floor(top / rowH);
        const last = Math.ceil((top + el.clientHeight) / rowH);
        return { first, last: Math.min(rows.length, last) };
    }

    function paint(force = false) {
        if (!rowH || !rows.length) return;
        const { first, last } = visible();
        const stale = force || (first < range.start + 4 && range.start > 0) || (last > range.end - 4 && range.end < rows.length);
        if (!stale && range.end > 0) return;
        const start = Math.max(0, first - OVERSCAN);
        const end = Math.min(rows.length, last + OVERSCAN);
        rendered.clear();
        const trs = [];
        for (let i = start; i < end; i++) {
            const tr = renderRow(rows[i], i);
            rendered.set(i, tr);
            trs.push(tr);
        }
        tbody.replaceChildren(spacer(start * rowH), ...trs, spacer((rows.length - end) * rowH));
        range = { start, end };
    }

    function measure() {
        // Render a first batch, read the real row height, then window properly.
        const first = Math.min(rows.length, 40);
        tbody.replaceChildren(...rows.slice(0, first).map(renderRow));
        const tr = tbody.querySelector("tr");
        rowH = tr ? tr.getBoundingClientRect().height || 22 : 22;
        range = { start: 0, end: 0 };
        paint(true);
    }

    function renderFoot() {
        if (rows.length === 0) return foot.replaceChildren(done ? (empty ?? "Nothing here.") : "");
        if (done) return foot.replaceChildren(`${rows.length} shown`);
        foot.replaceChildren(`${rows.length} loaded `, footAction ? h("button", { onclick: () => footAction.onClick(api) }, footAction.label) : null);
    }

    function maybeLoadMore() {
        if (done || loading) return;
        const { last } = rowH ? visible() : { last: 0 };
        if (!rowH || last > rows.length - PREFETCH) loadMore();
    }

    async function loadMore() {
        if (loading || done) return;
        loading = true;
        const mine = generation;
        try {
            const page = await fetch(cursor);
            if (mine !== generation) return;
            if (replacing) {
                // swap in one go, so the table never shows an empty moment
                replacing = false;
                rows = [];
                rendered.clear();
                range = { start: 0, end: 0 };
                if (!keepScroll) el.scrollTop = 0;
                keepScroll = false;
                if (!page.items.length) tbody.replaceChildren();
            }
            rows.push(...page.items);
            cursor = page.next;
            done = !page.next;
            if (!rowH) measure();
            else paint(true);
            renderFoot();
        } catch (err) {
            if (mine === generation) {
                done = true;
                replacing = false;
                foot.textContent = "";
                onError?.(err);
            }
        } finally {
            if (mine === generation) loading = false;
        }
        if (mine === generation) requestAnimationFrame(maybeLoadMore); // a tall viewport may need another page
    }

    // A new row density: re-measure the rows and draw them again, keeping the place in the list.
    const onDensity = () => {
        if (lead) relayout(false); // the lead column may have been switched
        if (!rows.length || !rowH) return;
        const topRow = Math.floor(Math.max(0, el.scrollTop - thead.offsetHeight) / rowH);
        measure();
        el.scrollTop = topRow * rowH;
        paint(true);
    };
    window.addEventListener("overture:density", onDensity);

    let frame = 0;
    el.addEventListener("scroll", () => {
        if (frame) return;
        frame = requestAnimationFrame(() => {
            frame = 0;
            paint();
            maybeLoadMore();
        });
    });

    /** Scroll just enough to bring row `index` into view (works with the virtualized window). */
    function scrollToIndex(index) {
        if (!rowH) return;
        const headH = thead.offsetHeight;
        const top = headH + index * rowH;
        if (top - headH < el.scrollTop) el.scrollTop = top - headH;
        else if (top + rowH > el.scrollTop + el.clientHeight) el.scrollTop = top + rowH - el.clientHeight;
        paint();
        maybeLoadMore();
    }

    /** Fetch pages until everything (or `max` rows) is loaded; resolves with the row count. */
    async function loadAll(max, onProgress) {
        const mine = generation;
        while (!done && rows.length < max && mine === generation) {
            if (loading) await new Promise((r) => setTimeout(r, 30));
            else {
                await loadMore();
                onProgress?.(rows.length);
            }
        }
        return rows.length;
    }

    const api = {
        el,
        rows: () => rows,
        loadAll,
        scrollToIndex,
        pageSize: () => Math.max(1, Math.floor(el.clientHeight / (rowH || 22)) - 1),
        /** Fetch the first page again; `keepPlace` leaves the scroll position as it is (a new sort order). */
        reload(keepPlace = false) {
            keepScroll = keepPlace;
            generation++;
            cursor = null;
            done = false;
            loading = false;
            if (rows.length) {
                replacing = true; // keep what is shown until the new rows are in
            } else {
                rowH = 0;
                range = { start: 0, end: 0 };
                rendered.clear();
                tbody.replaceChildren();
                foot.textContent = "";
            }
            return loadMore();
        },
        /** Show a different sort order in the header (the caller then reloads). */
        setSort(next) {
            sort = next;
            relayout(false);
        },
        /** Redraw the rows on screen (after their data changed in place). */
        repaint() {
            paint(true);
        },
        refreshSelection() {
            for (const [i, tr] of rendered) {
                const on = isSelected(rows[i]);
                tr.classList.toggle("sel", on);
            }
        },
        destroy() {
            closeMenu();
            resized.disconnect();
            window.removeEventListener("overture:density", onDensity);
            generation++;
        },
    };
    return api;
}
