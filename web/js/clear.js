import { h } from "./dom.js";

const CROSS =
    '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><circle cx="8" cy="8" r="8" fill="currentColor" opacity=".35"/><path d="M5.2 5.2l5.6 5.6M10.8 5.2l-5.6 5.6" stroke="var(--bg)" stroke-width="1.6" stroke-linecap="round" fill="none"/></svg>';

/** A round ✕ for the inside of an input. It keeps the input focused while it is pressed. */
export function clearButton(onclick, title = "Clear") {
    const button = h("button", { type: "button", class: "clear-x", title, "aria-label": title, tabindex: "-1", onclick });
    button.innerHTML = CROSS;
    button.addEventListener("mousedown", (e) => e.preventDefault());
    return button;
}

/**
 * Wrap a text input so a round ✕ appears inside it while it is focused and holds text; pressing it
 * empties the field and fires `input` so whatever listens (a live filter, a search) updates.
 */
export function clearable(input) {
    const wrap = h("span", { class: "clearable" });
    const sync = () => wrap.classList.toggle("filled", input.value !== "");
    input.replaceWith(wrap);
    wrap.append(
        input,
        clearButton(() => {
            input.value = "";
            input.dispatchEvent(new Event("input", { bubbles: true }));
            input.focus();
        }),
    );
    input.addEventListener("input", sync);
    input.addEventListener("focus", sync);
    return wrap;
}
