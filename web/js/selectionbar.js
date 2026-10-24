import { h } from "./dom.js";
import { icon } from "./icons.js";
import { formatLength } from "./logic.js";

const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

/**
 * A floating bar over the bottom of the list while songs are selected: how many (and what they add up to),
 * with Select all and Clear. It sits centred over the list, beside the edit panel, and only appears on
 * pages that have that panel.
 */
export function selectionBar(selection, { main, aside, getView }) {
    const count = h("strong", { class: "selbar-count" });
    const detail = h("span", { class: "selbar-detail muted" });
    const all = h("button", { class: "selbar-btn", title: "Select every song in this list", onclick: () => getView()?.selectAll?.() }, "Select all");
    const clear = h("button", { class: "selbar-btn", title: "Clear the selection (Esc)", onclick: () => selection.clear() }, "Clear");
    const x = h("button", { class: "selbar-x", "aria-label": "Clear the selection", title: "Clear the selection (Esc)", onclick: () => selection.clear() }, icon("close"));
    const el = h("div", { id: "selbar", role: "status", hidden: true }, h("span", { class: "selbar-dot" }), count, detail, h("span", { class: "selbar-sep" }), all, clear, x);
    document.body.append(el);

    function place() {
        const box = main.getBoundingClientRect();
        const side = aside.isConnected ? aside.getBoundingClientRect().width : 0;
        const room = Math.max(0, box.width - side);
        el.style.left = `${box.left + Math.max(0, (room - el.offsetWidth) / 2)}px`;
    }

    function update() {
        const tracks = selection.tracks;
        const show = tracks.length > 0 && aside.isConnected && document.body.dataset.mode === "app";
        if (!show) {
            el.hidden = true;
            return;
        }
        const albums = new Set(tracks.map((t) => t.album_key)).size;
        const seconds = tracks.reduce((n, t) => n + (t.length_s || 0), 0);
        count.textContent = `${tracks.length.toLocaleString()} selected`;
        detail.textContent = [plural(albums, "album"), formatLength(seconds)].filter(Boolean).join(" · ");
        all.hidden = !getView()?.selectAll;
        el.hidden = false;
        place();
    }

    selection.on(update);
    window.addEventListener("hashchange", () => setTimeout(update, 0));
    window.addEventListener("resize", update);
    new ResizeObserver(update).observe(main);
    return { el, update };
}
