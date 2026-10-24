import { h } from "./dom.js";
import { readFolded } from "./editor.js";
import { icon } from "./icons.js";

/**
 * The button that shows or hides the edit panel (the panel is gone entirely while hidden). It lives in the
 * bars of the pages that have the panel and follows the panel's state through `overture:editor-state`.
 */
export function editorToggleButton() {
    const button = h("button", { class: "icon-button editor-toggle", type: "button", onclick: () => window.dispatchEvent(new Event("overture:toggle-editor")) }, icon("sidebar"));
    const show = (folded) => {
        button.classList.toggle("on", !folded);
        button.title = folded ? "Show the edit panel" : "Hide the edit panel";
        button.setAttribute("aria-label", button.title);
        button.setAttribute("aria-pressed", String(!folded));
    };
    show(readFolded());
    const follow = (e) => show(e.detail.folded);
    window.addEventListener("overture:editor-state", follow);
    // the page that holds the button is replaced when you navigate: stop listening then
    const observer = new MutationObserver(() => {
        if (button.isConnected) return;
        window.removeEventListener("overture:editor-state", follow);
        observer.disconnect();
    });
    observer.observe(document.body, { childList: true, subtree: true });
    return button;
}
