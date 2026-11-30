import { api } from "./api.js";
import { fill, h } from "./dom.js";
import { clearable } from "./clear.js";
import { DENSITIES, getCovers, getDensity, getStripes, setCovers, setDensity, setStripes } from "./density.js";
import { editorToggleButton } from "./editortoggle.js";
import { icon } from "./icons.js";

/** Filters of the browsing lists, kept in the page's hash (`missing=genre,date&audit=whitespace`). */
export function readFilters(hash = location.hash) {
    const params = new URLSearchParams(hash.split("?")[1] ?? "");
    const list = (name) => (params.get(name) ?? "").split(",").filter(Boolean);
    return { missing: list("missing"), audit: list("audit") };
}

/** The text typed into the bar's search box (kept in the hash as `find=`). */
export const readFind = (hash = location.hash) => new URLSearchParams(hash.split("?")[1] ?? "").get("find") ?? "";

/** The filters and the search text as API query parameters (omitted when empty). */
export function filterQuery(filters = readFilters()) {
    return { missing: filters.missing.join(",") || undefined, audit: filters.audit.join(",") || undefined, find: readFind().trim() || undefined };
}

export const hasFilters = (filters = readFilters()) => filters.missing.length + filters.audit.length > 0;

/** Anything narrowing the list: ticked filters or search text. */
export const isFiltered = () => hasFilters() || readFind().trim() !== "";

/** `hash` with its filters replaced. A selected row or other position is dropped: it may no longer be listed. */
export function hashWith(hash, filters) {
    const [path, query = ""] = hash.split("?");
    const params = new URLSearchParams(query);
    params.delete("select");
    for (const [name, values] of Object.entries(filters)) {
        if (values.length) params.set(name, values.join(","));
        else params.delete(name);
    }
    const rest = params.toString();
    return rest ? `${path}?${rest}` : path;
}

// The filters last chosen: they follow you between the browsing pages until you change them.
let sticky = { missing: [], audit: [] };

/** Choose filters: remembered for the other browsing pages, and written to the current page's hash. */
export function setFilters(filters, { navigate = true } = {}) {
    sticky = { missing: [...filters.missing], audit: [...filters.audit] };
    const next = hashWith(location.hash, sticky);
    // without navigating, the address is only updated: the page reloads its list itself
    if (navigate) location.hash = next;
    else history.replaceState(null, "", next);
}

/** `hash` of a browsing page, carrying the remembered filters when it names none (a sidebar link, a row's link). */
export function carryFilters(hash) {
    if (!/^#\/(tracks|albums|artists|directories)(?=[/?]|$)/.test(hash)) return hash;
    const named = readFilters(hash);
    if (hasFilters(named)) {
        sticky = named; // a bookmark or a pasted link
        return hash;
    }
    return hasFilters(sticky) ? hashWith(hash, sticky) : hash;
}

/** Add the active filters to URLSearchParams that are about to be written to the hash. */
export function withFilters(params, filters = readFilters()) {
    for (const [name, values] of Object.entries(filters)) if (values.length) params.set(name, values.join(","));
    if (readFind()) params.set("find", readFind());
    return params;
}

/**
 * The frozen bar above a browsing list: the page's title and a search box on the left (it filters
 * the list as you type: `onFind` reloads it), a Filter button (icon only) and a gear (row spacing) on the right. The drop-down offers tags a track can lack and the audit's checks;
 * Each tick takes effect at once: the choice is written to the hash and the list reloads in place.
 * `covers` and `stripes` say whether the gear offers those switches: a boolean, or a function asked each time
 * the options open (the albums page has them only while it shows a table, not cards).
 */
export function filterBar({ title, onFind, editor = false, filter = true, covers = false, stripes = true }) {
    let active = readFilters();
    let choices = null;
    let draft = null;

    const panel = h("div", { class: "filter-panel", hidden: true });
    const count = active.missing.length + active.audit.length;
    const badge = () => {
        const n = active.missing.length + active.audit.length;
        return n ? h("span", { class: "count-badge" }, String(n)) : null;
    };
    const button = h("button", { class: "filter-button icon-button", title: "Filter by missing fields and audit results", "aria-label": "Filter", onclick: () => toggle() }, icon("filter"), badge());
    let pillBox = pills();
    let findTimer;
    const findBox = h("input", {
        type: "search",
        class: "find",
        value: readFind(),
        placeholder: "Filter this list…",
        spellcheck: "false",
        autocomplete: "off",
        title: "Narrows the list as you type. Also: artist:x album:y year:1990..1999 genre:rock",
        oninput: () => {
            clearTimeout(findTimer);
            findTimer = setTimeout(() => {
                // the address records it without a navigation: the list is reloaded in place
                const params = new URLSearchParams(location.hash.split("?")[1] ?? "");
                const text = findBox.value.trim();
                if (text) params.set("find", text);
                else params.delete("find");
                params.delete("select");
                const rest = params.toString();
                history.replaceState(null, "", `${location.hash.split("?")[0]}${rest ? `?${rest}` : ""}`);
                onFind?.();
            }, 200);
        },
    });
    // the gear: how much air the rows get, and whether they alternate in colour
    const viewPanel = h("div", { class: "filter-panel view-panel", hidden: true });
    const gear = h("button", { class: "icon-button", title: "List options", "aria-label": "List options", onclick: () => toggleView() }, icon("gear"));
    function toggleView() {
        if (!viewPanel.hidden) return closeView();
        close();
        const spacing = h(
            "div",
            { class: "segmented", role: "radiogroup", "aria-label": "Size" },
            ...DENSITIES.map((d) =>
                h(
                    "button",
                    {
                        type: "button",
                        role: "radio",
                        "aria-checked": String(d.id === getDensity()),
                        class: d.id === getDensity() ? "on" : "",
                        onclick: () => {
                            setDensity(d.id);
                            spacing.querySelectorAll("button").forEach((x) => {
                                x.classList.toggle("on", x === spacing.children[DENSITIES.indexOf(d)]);
                                x.setAttribute("aria-checked", String(x.classList.contains("on")));
                            });
                        },
                    },
                    d.label,
                ),
            ),
        );
        const offered = (option) => (typeof option === "function" ? option() : option);
        const showCovers = offered(covers);
        const showStripes = offered(stripes);
        fill(
            viewPanel,
            h("div", { class: "fp-block" }, h("div", { class: "fp-label" }, "Size"), spacing),
            showCovers || showStripes ? h("div", { class: "fp-head" }, h("strong", {}, "List options")) : null,
            showCovers
                ? h(
                      "label",
                      { class: "fp-switch" },
                      h("span", { class: "fp-switch-text" }, h("span", {}, "Album covers")),
                      h("input", { type: "checkbox", class: "switch", checked: getCovers(), onchange: (e) => setCovers(e.target.checked) }),
                  )
                : null,
            showStripes
                ? h(
                      "label",
                      { class: "fp-switch" },
                      h("span", { class: "fp-switch-text" }, h("span", {}, "Alternating row colors")),
                      h("input", { type: "checkbox", class: "switch", checked: getStripes(), onchange: (e) => setStripes(e.target.checked) }),
                  )
                : null,
        );
        viewPanel.hidden = false;
        document.addEventListener("mousedown", outsideView, true);
        document.addEventListener("keydown", escapeView, true);
    }
    function closeView() {
        viewPanel.hidden = true;
        document.removeEventListener("mousedown", outsideView, true);
        document.removeEventListener("keydown", escapeView, true);
    }
    const outsideView = (e) => !viewPanel.parentElement.contains(e.target) && closeView();
    const escapeView = (e) => e.key === "Escape" && (e.stopPropagation(), closeView());

    const titleEl = h("strong", {}, title);
    const bar = h(
        "div",
        { class: "filterbar" },
        titleEl,
        filter ? clearable(findBox) : null,
        filter ? pillBox : null,
        h("span", { class: "spacer" }),
        filter ? h("div", { class: "filter-anchor" }, button, panel) : null,
        h("div", { class: "filter-anchor" }, gear, viewPanel),
        editor ? editorToggleButton() : null,
    );

    function pills() {
        const label = (ids, all) => ids.map((id) => all?.find((c) => c.id === id)?.label ?? id).join(", ");
        const pill = (kind, text, group) =>
            h(
                "span",
                { class: "pill" },
                `${kind}: ${text} `,
                h("button", { class: "pill-x", title: "Remove this filter", "aria-label": "Remove this filter", onclick: () => setFilters({ ...readFilters(), [group]: [] }) }, "✕"),
            );
        return h(
            "span",
            { class: "pills" },
            active.missing.length ? pill("Missing", label(active.missing, choices?.missing), "missing") : null,
            active.audit.length ? pill("Audit", label(active.audit, choices?.audit), "audit") : null,
        );
    }

    async function toggle() {
        if (!panel.hidden) return close();
        draft = { missing: new Set(active.missing), audit: new Set(active.audit) };
        panel.hidden = false;
        panel.replaceChildren(h("div", { class: "muted pad" }, "Loading…"));
        try {
            choices = await api("/filters");
        } catch (err) {
            panel.replaceChildren(h("div", { class: "pad" }, err.message));
            return;
        }
        draw();
        document.addEventListener("mousedown", outside, true);
        document.addEventListener("keydown", escape, true);
    }

    function close() {
        panel.hidden = true;
        document.removeEventListener("mousedown", outside, true);
        document.removeEventListener("keydown", escape, true);
    }
    const outside = (e) => !bar.querySelector(".filter-anchor").contains(e.target) && close();
    const escape = (e) => e.key === "Escape" && (e.stopPropagation(), close());

    const GROUPS = [
        { key: "missing", icon: "alert", title: "Missing", note: "Songs without these tags" },
        { key: "audit", icon: "audit", title: "Audit results", note: "Songs with these problems" },
    ];
    const ticked = () => draft.missing.size + draft.audit.size;

    function section(g) {
        const count = h("span", { class: "fp-n" });
        const sync = () => {
            count.textContent = draft[g.key].size ? String(draft[g.key].size) : "";
            count.hidden = !draft[g.key].size;
        };
        sync();
        return h(
            "section",
            { class: "fp-group" },
            h(
                "div",
                { class: "fp-group-head" },
                h("span", { class: "fp-group-icon" }, icon(g.icon)),
                h("div", {}, h("div", { class: "fp-group-title" }, g.title, count), h("div", { class: "muted fp-group-note" }, g.note)),
            ),
            h(
                "div",
                { class: "fp-items" },
                ...(choices[g.key].length
                    ? choices[g.key].map((c) =>
                          h(
                              "label",
                              { class: `fp-item${draft[g.key].has(c.id) ? " on" : ""}` },
                              h("input", {
                                  type: "checkbox",
                                  checked: draft[g.key].has(c.id),
                                  onchange: (e) => {
                                      e.target.checked ? draft[g.key].add(c.id) : draft[g.key].delete(c.id);
                                      e.target.closest(".fp-item").classList.toggle("on", e.target.checked);
                                      sync();
                                      headCount();
                                      apply();
                                  },
                              }),
                              h("span", { class: "fp-item-label" }, c.label),
                              c.open != null ? h("span", { class: "fp-count" }, c.open.toLocaleString()) : null,
                          ),
                      )
                    : [h("div", { class: "muted fp-none" }, "Nothing to filter by")]),
            ),
        );
    }

    let headNote = null;
    let clearAll = null;
    function headCount() {
        const n = ticked();
        headNote.textContent = n ? `${n} filter${n === 1 ? "" : "s"} on` : "Nothing filtered";
        clearAll.hidden = !n;
    }

    /** Take the ticked items as the filters now: the address, the badge and pills follow, and the list reloads. */
    function apply() {
        setFilters({ missing: [...draft.missing], audit: [...draft.audit] }, { navigate: false });
        active = readFilters();
        button.querySelector(".count-badge")?.remove();
        button.append(...[badge()].filter(Boolean));
        const next = pills();
        pillBox.replaceWith(next);
        pillBox = next;
        onFind?.();
    }

    function draw() {
        headNote = h("span", { class: "muted" });
        clearAll = h(
            "button",
            {
                class: "link",
                onclick: () => {
                    draft.missing.clear();
                    draft.audit.clear();
                    draw();
                    apply();
                },
            },
            "Clear all",
        );
        panel.replaceChildren(
            h("div", { class: "fp-head" }, h("strong", {}, "Filter songs"), headNote, h("span", { class: "spacer" }), clearAll),
            h("div", { class: "fp-cols" }, ...GROUPS.map(section)),
        );
        headCount();
    }

    // Active filters are named by their labels once the choices are known.
    if (count)
        api("/filters")
            .then((found) => {
                choices = found;
                const next = pills();
                pillBox.replaceWith(next);
                pillBox = next;
            })
            .catch(() => {});

    return {
        el: bar,
        /** Replace the title (text or elements), e.g. once the album it names is known. */
        setTitle: (next) => titleEl.replaceChildren(...[next].flat()),
        destroy: () => {
            clearTimeout(findTimer);
            close();
            closeView();
        },
    };
}
