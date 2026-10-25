import { h } from "./dom.js";

/** The look of the app: "classic" (dark, the default) or "plain" (light, flat, square). Remembered per browser. */
export const LOOKS = [
    { id: "classic", label: "Classic", blurb: "Dark, with soft corners." },
    { id: "plain", label: "Plain", blurb: "Light and flat, with straight lines and square corners." },
    { id: "plain-dark", label: "Plain, dark", blurb: "The same straight lines on a dark background." },
];

const KEY = "overture.look";

export function getLook() {
    try {
        const saved = localStorage.getItem(KEY);
        if (LOOKS.some((l) => l.id === saved)) return saved;
    } catch {
        /* storage unavailable: classic */
    }
    return "classic";
}

export function applyLook(id = getLook()) {
    const root = document.documentElement;
    if (id === "classic") delete root.dataset.look;
    else root.dataset.look = id;
    root.style.colorScheme = id === "plain" ? "light" : "";
}

export function setLook(id) {
    try {
        localStorage.setItem(KEY, id);
    } catch {
        /* the choice just does not stick */
    }
    applyLook(id);
}

/** Settings → Appearance. */
export function appearanceView() {
    const el = h("div", { class: "list page" });
    const draw = () => {
        const now = getLook();
        el.replaceChildren(
            h("h1", { class: "page-title" }, "Appearance"),
            h(
                "section",
                { class: "panel" },
                h("h3", {}, "Look"),
                h(
                    "div",
                    { class: "looks", role: "radiogroup", "aria-label": "Look" },
                    ...LOOKS.map((l) =>
                        h(
                            "button",
                            {
                                type: "button",
                                role: "radio",
                                "aria-checked": String(l.id === now),
                                class: `look look-${l.id} ${l.id === now ? "on" : ""}`,
                                onclick: () => {
                                    setLook(l.id);
                                    draw();
                                },
                            },
                            h("span", { class: "look-sample" }, h("i"), h("i"), h("i")),
                            h("strong", {}, l.label),
                            h("span", { class: "muted" }, l.blurb),
                        ),
                    ),
                ),
                h("p", { class: "muted" }, "Kept in this browser only."),
            ),
        );
    };
    draw();
    return { el, reload: () => {}, destroy() {} };
}
