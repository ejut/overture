import { h } from "./dom.js";

/**
 * A dialog over the current page: a title, a scrolling body and a footer of buttons. Escape or a
 * click on the backdrop closes it. Returns `{ body, footer, close }`; `onClose` runs once.
 */
export function openModal({ title, wide = false, xl = false, small = false, onClose }) {
    const body = h("div", { class: "modal-body" });
    const footer = h("div", { class: "modal-foot" });
    const closeButton = h("button", { class: "modal-x", title: "Close", "aria-label": "Close", onclick: () => close() }, "✕");
    const card = h(
        "div",
        { class: `modal-card${wide ? " wide" : ""}${xl ? " xl" : ""}${small ? " small" : ""}`, role: "dialog", "aria-modal": "true", "aria-label": title },
        h("div", { class: "modal-head" }, h("strong", {}, title), closeButton),
        body,
        footer,
    );
    const backdrop = h("div", { class: "modal-backdrop" }, card);
    const opener = document.activeElement;

    function close() {
        if (!backdrop.isConnected) return;
        document.removeEventListener("keydown", onKey, true);
        window.removeEventListener("hashchange", close);
        backdrop.remove();
        opener?.focus?.();
        onClose?.();
    }
    function onKey(e) {
        if ([...document.querySelectorAll(".modal-backdrop")].at(-1) !== backdrop) return; // only the dialog on top reacts
        if (e.key === "Escape") {
            e.stopPropagation();
            close();
        }
    }
    backdrop.addEventListener("mousedown", (e) => e.target === backdrop && close());
    document.addEventListener("keydown", onKey, true);
    window.addEventListener("hashchange", close);
    document.body.append(backdrop);
    card.tabIndex = -1;
    card.focus();
    return { body, footer, close };
}
