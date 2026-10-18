import { h } from "./dom.js";

/**
 * A virtualized table fed by keyset-paginated pages.
 *
 * Rows are kept in memory, but only the ones near the viewport exist in the DOM (spacer rows
 * stand in for the rest), so scrolling through tens of thousands of tracks stays cheap. More
 * pages are fetched as the viewport nears the end of what has been loaded. This relies on
 * every row having the same height, which it measures from the first rendered row: cells must
 * not wrap.
 *
 *   columns:  [{label, width, cls, sort, cell(row, index) -> string|Node}]
 *   fetch:    (cursor) -> Promise<{items, next}>   (next null when exhausted)
 *   onRow:    (row, index, event) -> void, makes rows clickable
 *   checkbox: add a leading checkbox column (row clicks are handled by onRow)
 *   rowHeight: px, the same for every row (default 22)
 *   footAction: {label, onClick(grid)} shown under the rows while more pages remain
 *   isSelected: (row) -> bool, drives the row highlight; call refreshSelection() on change
 *   sort/onSort: {key, dir} currently applied, and a callback (key, dir) when a header whose
 *             column has a `sort` key is clicked (the caller reloads with the new order)
 */
const OVERSCAN = 30; // rows rendered beyond each edge of the viewport
const PREFETCH = 120; // start loading the next page when this close to the end of the loaded rows

export function grid({ columns, fetch, onRow, checkbox = false, isSelected = () => false, empty, onError, sort, onSort, rowHeight = 22, footAction }) {
  let rows = [];
  let cursor = null;
  let done = false;
  let loading = false;
  let generation = 0;
  let rowH = 0; // measured
  let range = { start: 0, end: 0 };
  const rendered = new Map(); // row index -> <tr> currently in the DOM

  const cols = checkbox ? [{ width: "24px" }, ...columns] : columns;
  const arrow = (c) => (sort && c.sort === sort.key ? (sort.dir === "desc" ? " ▼" : " ▲") : "");
  const headCell = (c) => {
    if (checkbox && c === cols[0]) return h("th", {}, "");
    if (!c.sort || !onSort) return h("th", { class: c.cls }, c.label);
    const next = sort?.key === c.sort && sort.dir === "asc" ? "desc" : "asc";
    return h("th", { class: `${c.cls ?? ""} sortable`, title: `Sort by ${c.label}`, onclick: () => onSort(c.sort, next) }, c.label, arrow(c));
  };
  const thead = h("thead", {}, h("tr", {}, ...cols.map(headCell)));
  const tbody = h("tbody");
  const table = h(
    "table",
    { class: "grid" },
    h("colgroup", {}, ...cols.map((c) => h("col", { style: c.width ? `width:${c.width}` : "" }))),
    thead,
    tbody,
  );
  const foot = h("div", { class: "foot" });
  const el = h("div", { class: "list" }, table, foot);

  const spacer = (height) =>
    h("tr", { class: "spacer", "aria-hidden": "true", style: `height:${height}px` }, h("td", { colspan: cols.length, style: "padding:0;border:0" }));

  function renderRow(row, index) {
    const cells = columns.map((c) => h("td", { class: c.cls }, c.cell(row, index)));
    const box = checkbox ? h("td", {}, h("input", { type: "checkbox", checked: isSelected(row) })) : null;
    const tr = h("tr", { class: `${onRow ? "clickable" : ""} ${isSelected(row) ? "sel" : ""}`, style: `height:${rowHeight}px` }, box, ...cells);
    if (onRow) tr.addEventListener("click", (e) => onRow(row, index, e));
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
    const stale = force || first < range.start + 4 && range.start > 0 || last > range.end - 4 && range.end < rows.length;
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
    foot.replaceChildren(
      `${rows.length} loaded `,
      footAction ? h("button", { onclick: () => footAction.onClick(api) }, footAction.label) : null,
    );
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
      rows.push(...page.items);
      cursor = page.next;
      done = !page.next;
      if (!rowH) measure();
      else paint(true);
      renderFoot();
    } catch (err) {
      if (mine === generation) {
        done = true;
        foot.textContent = "";
        onError?.(err);
      }
    } finally {
      if (mine === generation) loading = false;
    }
    if (mine === generation) requestAnimationFrame(maybeLoadMore); // a tall viewport may need another page
  }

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
    reload() {
      generation++;
      rows = [];
      cursor = null;
      done = false;
      loading = false;
      rowH = 0;
      range = { start: 0, end: 0 };
      rendered.clear();
      tbody.replaceChildren();
      foot.textContent = "";
      el.scrollTop = 0;
      return loadMore();
    },
    refreshSelection() {
      for (const [i, tr] of rendered) {
        const on = isSelected(rows[i]);
        tr.classList.toggle("sel", on);
        const box = tr.querySelector("input[type=checkbox]");
        if (box) box.checked = on;
      }
    },
    destroy() {
      generation++;
    },
  };
  return api;
}
