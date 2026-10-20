import { api, qs } from "./api.js";
import { h } from "./dom.js";

const SEP = ";";
const YES_NO = [{ value: "yes" }, { value: "no" }];

/** Fields that suggest what the library already uses; the rest are free text or numbers. */
export const suggestsValues = (field) => field.bool || ["artists", "album", "album_artists", "genres", "composers", "comment"].includes(field.key);

/** Split a list field's text at the cursor: what comes before the value being typed, and that value. */
export function currentPart(text, caret, list) {
    if (!list) return { before: "", typed: text };
    const start = text.lastIndexOf(SEP, caret - 1) + 1;
    const end = text.indexOf(SEP, caret);
    return { before: text.slice(0, start), typed: text.slice(start, end < 0 ? text.length : end).trim(), after: end < 0 ? "" : text.slice(end) };
}

/** The new field text once `value` replaces the part being typed. */
export function withValue(text, caret, list, value) {
    if (!list) return value;
    const { before, after = "" } = currentPart(text, caret, list);
    const lead = before && !/\s$/.test(before) ? `${before} ` : before;
    return `${lead}${value}${after}`;
}

/**
 * Drop-down of values already used in the library (GET /api/values) under an edit-panel input.
 * Lists complete the part after the last `;`. Arrow keys move, Enter/Tab/click pick, Escape closes.
 */
export function attachValues(input, field) {
    const box = h("div", { class: "values", role: "listbox", hidden: true });
    input.after(box);
    let items = [];
    let active = -1;
    let timer;
    let latest = 0;

    const close = () => {
        box.hidden = true;
        items = [];
        active = -1;
    };
    const pick = (value) => {
        const caret = input.selectionStart ?? input.value.length;
        input.value = withValue(input.value, caret, field.list, value);
        input.dispatchEvent(new Event("input"));
        close();
    };
    const mark = (i) => {
        items[active]?.classList.remove("on");
        active = i;
        items[active]?.classList.add("on");
    };

    async function lookup() {
        const caret = input.selectionStart ?? input.value.length;
        const { typed } = currentPart(input.value, caret, field.list);
        const mine = ++latest;
        let found;
        try {
            found = field.bool ? YES_NO.filter((v) => v.value.startsWith(typed.toLowerCase())) : await api(`/values${qs({ field: field.key, q: typed, limit: 8 })}`);
        } catch {
            return close(); // suggestions are a convenience
        }
        if (mine !== latest || document.activeElement !== input) return;
        found = found.filter((v) => v.value !== typed);
        if (!found.length) return close();
        items = found.map((v) =>
            h("div", { class: "values-item", role: "option", onclick: () => pick(v.value) }, h("span", {}, v.value), v.tracks ? h("span", { class: "muted" }, String(v.tracks)) : null),
        );
        box.replaceChildren(...items);
        active = -1;
        box.hidden = false;
    }

    const soon = () => {
        clearTimeout(timer);
        timer = setTimeout(lookup, 120);
    };
    input.addEventListener("input", soon);
    input.addEventListener("focus", soon);
    input.addEventListener("keydown", (e) => {
        if (box.hidden || !items.length) return;
        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            const next = active + (e.key === "ArrowDown" ? 1 : -1);
            mark(next >= items.length ? -1 : next < -1 ? items.length - 1 : next);
            items[active]?.scrollIntoView({ block: "nearest" });
        } else if ((e.key === "Enter" || e.key === "Tab") && active >= 0) {
            e.preventDefault();
            items[active].click();
        } else if (e.key === "Escape") {
            e.stopPropagation();
            close();
        }
    });
    box.addEventListener("mousedown", (e) => e.preventDefault()); // keep the input focused while clicking
    input.addEventListener("blur", () => {
        clearTimeout(timer);
        latest++;
        close();
    });
}
