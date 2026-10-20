import { api, qs } from "./api.js";
import { h } from "./dom.js";

/** Where a suggestion leads. */
export function suggestionHref(kind, item) {
    if (kind === "artists") return `#/albums?artist=${encodeURIComponent(item.artist_key)}`;
    if (kind === "albums") return `#/album/${encodeURIComponent(item.album_key)}`;
    return `#/tracks?album=${encodeURIComponent(item.album_key)}&sort=track&select=${item.id}`;
}

/** The full search for what was typed. */
export const searchHref = (text) => (text.trim() ? `#/tracks?q=${encodeURIComponent(text.trim())}` : "#/tracks");

const SECTIONS = [
    ["artists", "Artists", (a) => [a.name, `${a.tracks} tracks`]],
    ["albums", "Albums", (a) => [a.album, a.album_artist]],
    ["songs", "Songs", (s) => [s.title, [s.artist, s.album].filter(Boolean).join(" · ")]],
];

/**
 * Typeahead under the search field: artists, albums and songs that fuzzily match (typos and
 * unfinished words are fine), from GET /api/suggest. Arrow keys move, Enter opens the highlighted
 * item or, with none highlighted, runs the full search; Escape closes.
 */
export function attachSuggestions(input) {
    const box = h("div", { id: "suggest", role: "listbox", hidden: true });
    input.parentElement.append(box);
    box.hidden = true;
    let items = []; // {href, el}
    let active = -1;
    let timer;
    let latest = 0;

    const close = () => {
        box.hidden = true;
        items = [];
        active = -1;
    };
    const go = (href) => {
        close();
        location.hash = href;
    };
    const mark = (i) => {
        items[active]?.el.classList.remove("on");
        active = i;
        items[active]?.el.classList.add("on");
        items[active]?.el.scrollIntoView({ block: "nearest" });
    };

    function show(found, text) {
        items = [];
        const parts = [];
        for (const [kind, label, lines] of SECTIONS) {
            if (!found[kind]?.length) continue;
            parts.push(h("div", { class: "suggest-head" }, label));
            for (const item of found[kind]) {
                const [main, sub] = lines(item);
                const href = suggestionHref(kind, item);
                const el = h(
                    "div",
                    { class: "suggest-item", role: "option", onclick: () => go(href) },
                    h("span", { class: "main" }, main || "(untitled)"),
                    sub ? h("span", { class: "muted sub" }, sub) : null,
                );
                items.push({ href, el });
                parts.push(el);
            }
        }
        const all = h("div", { class: "suggest-item all", role: "option", onclick: () => go(searchHref(text)) }, `Search all songs for “${text.trim()}”`);
        items.push({ href: searchHref(text), el: all });
        parts.push(all);
        box.replaceChildren(...parts);
        active = -1;
        box.hidden = false;
    }

    input.addEventListener("input", () => {
        clearTimeout(timer);
        const text = input.value;
        if (!text.trim()) return close();
        timer = setTimeout(async () => {
            const mine = ++latest;
            try {
                const found = await api(`/suggest${qs({ q: text })}`);
                if (mine === latest && document.activeElement === input) show(found, text);
            } catch {
                /* suggestions are a convenience: Enter still runs the full search */
            }
        }, 120);
    });

    input.addEventListener("keydown", (e) => {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            if (box.hidden || !items.length) return;
            e.preventDefault();
            const step = e.key === "ArrowDown" ? 1 : -1;
            let next = active + step;
            if (next >= items.length)
                next = -1; // past the end: back to the typed text
            else if (next < -1) next = items.length - 1;
            mark(next);
        } else if (e.key === "Enter") {
            e.preventDefault();
            clearTimeout(timer);
            latest++;
            go(active >= 0 ? items[active].href : searchHref(input.value));
        } else if (e.key === "Escape") close();
    });

    box.addEventListener("mousedown", (e) => e.preventDefault()); // keep the input focused while clicking
    input.addEventListener("blur", close);
    window.addEventListener("hashchange", close);
}
