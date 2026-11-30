import { fill, h } from "./dom.js";

/** How many songs the `ids=` route can list (the API caps it). */
const MAX_SHOW = 500;

/**
 * The selection in the footer: "12 selected · Show · Clear". The selection is kept across pages, so this is
 * where songs picked elsewhere stay visible. Hidden while nothing is selected.
 */
export function selectionStatus(selection) {
    const el = h("span", { class: "foot-sel", hidden: true });
    const draw = () => {
        const n = selection.size;
        el.hidden = n === 0;
        if (!n) return el.replaceChildren();
        const ids = selection.tracks.map((t) => t.id);
        fill(
            el,
            h("span", { class: "foot-sel-dot", "aria-hidden": "true" }),
            h("span", {}, `${n.toLocaleString()} selected`),
            n <= MAX_SHOW ? h("button", { type: "button", class: "foot-link", title: "List the selected songs", onclick: () => (location.hash = `#/tracks?ids=${ids.join(",")}`) }, "Show") : null,
            h("button", { type: "button", class: "foot-link", title: "Clear the selection (Esc)", onclick: () => selection.clear() }, "Clear"),
        );
    };
    selection.on(draw);
    draw();
    return el;
}
