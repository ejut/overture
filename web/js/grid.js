import { h } from "./dom.js";

/**
 * A table that loads pages as you scroll (keyset cursors from the API).
 *
 *   columns:  [{label, width, cls, cell(row, index) -> string|Node}]
 *   fetch:    (cursor) -> Promise<{items, next}>   (next null when exhausted)
 *   onRow:    (row, index, event) -> void, makes rows clickable
 *   checkbox: add a leading checkbox column (row clicks are handled by onRow)
 *   isSelected: (row) -> bool, drives the row highlight; call refreshSelection() on change
 *   sort/onSort: {key, dir} currently applied, and a callback (key, dir) when a header whose
 *             column has a `sort` key is clicked (the caller reloads with the new order)
 */
export function grid({ columns, fetch, onRow, checkbox = false, isSelected = () => false, empty, onError, sort, onSort }) {
  let rows = [];
  let cursor = null;
  let done = false;
  let loading = false;
  let generation = 0;
  const trs = [];

  const cols = checkbox ? [{ width: "24px" }, ...columns] : columns;
  const arrow = (c) => (sort && c.sort === sort.key ? (sort.dir === "desc" ? " ▼" : " ▲") : "");
  const headCell = (c) => {
    if (checkbox && c === cols[0]) return h("th", {}, "");
    if (!c.sort || !onSort) return h("th", { class: c.cls }, c.label);
    const next = sort?.key === c.sort && sort.dir === "asc" ? "desc" : "asc";
    return h("th", { class: `${c.cls ?? ""} sortable`, title: `Sort by ${c.label}`, onclick: () => onSort(c.sort, next) }, c.label, arrow(c));
  };
  const head = h("tr", {}, ...cols.map(headCell));
  const tbody = h("tbody");
  const table = h(
    "table",
    { class: "grid" },
    h("colgroup", {}, ...cols.map((c) => h("col", { style: c.width ? `width:${c.width}` : "" }))),
    h("thead", {}, head),
    tbody,
  );
  const foot = h("div", { class: "foot" });
  const sentinel = h("div", { style: "height:1px" });
  const el = h("div", { class: "list" }, table, foot, sentinel);

  const observer = new IntersectionObserver(
    (entries) => entries.some((e) => e.isIntersecting) && loadMore(),
    { root: el, rootMargin: "600px" },
  );
  observer.observe(sentinel);

  function renderRow(row, index) {
    const cells = columns.map((c) => h("td", { class: c.cls }, c.cell(row, index)));
    const box = checkbox ? h("td", {}, h("input", { type: "checkbox", checked: isSelected(row) })) : null;
    const tr = h("tr", { class: `${onRow ? "clickable" : ""} ${isSelected(row) ? "sel" : ""}` }, box, ...cells);
    if (onRow) tr.addEventListener("click", (e) => onRow(row, index, e));
    trs[index] = tr;
    return tr;
  }

  async function loadMore() {
    if (loading || done) return;
    loading = true;
    const mine = generation;
    try {
      const page = await fetch(cursor);
      if (mine !== generation) return;
      const start = rows.length;
      rows.push(...page.items);
      tbody.append(...page.items.map((row, i) => renderRow(row, start + i)));
      cursor = page.next;
      done = !page.next;
      foot.textContent = rows.length === 0 ? (empty ?? "Nothing here.") : done ? `${rows.length} shown` : "";
    } catch (err) {
      if (mine === generation) {
        done = true;
        foot.textContent = "";
        onError?.(err);
      }
    } finally {
      if (mine === generation) loading = false;
    }
  }

  return {
    el,
    rows: () => rows,
    reload() {
      generation++;
      rows = [];
      trs.length = 0;
      cursor = null;
      done = false;
      loading = false;
      tbody.replaceChildren();
      foot.textContent = "";
      el.scrollTop = 0;
      return loadMore();
    },
    refreshSelection() {
      rows.forEach((row, i) => {
        const on = isSelected(row);
        trs[i]?.classList.toggle("sel", on);
        const box = trs[i]?.querySelector("input[type=checkbox]");
        if (box) box.checked = on;
      });
    },
    destroy() {
      generation++;
      observer.disconnect();
    },
  };
}
