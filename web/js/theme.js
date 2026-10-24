import { h } from "./dom.js";

/** Themes change more than colour: type, rounding, surfaces and controls (see the end of app.css). */
export const THEMES = [
    { id: "red", label: "Red", note: "Clean and soft, with a red accent." },
    { id: "ember", label: "Ember", note: "Red with gradients, a soft glow, layered shadows and roomier rounding." },
    { id: "paper", label: "Paper", note: "Warm cream, serif headings, square corners and fine outlines." },
    { id: "terminal", label: "Terminal", note: "Monospace on near-black, sharp edges, a blinking cursor." },
    { id: "glass", label: "Glass", note: "Frosted panels over a soft gradient, big rounded corners." },
    { id: "everforest", label: "Everforest", note: "The Everforest terminal palette: soft greens on a mossy dark, monospace, gently rounded." },
];
export const MODES = [
    { id: "system", label: "Match my system" },
    { id: "light", label: "Light" },
    { id: "dark", label: "Dark" },
];

const THEME_KEY = "overture.theme";
const LEGACY = { apple: "red" }; // the old name of the default theme
const MODE_KEY = "overture.mode";

const read = (key, allowed, fallback) => {
    try {
        const v = LEGACY[localStorage.getItem(key)] ?? localStorage.getItem(key);
        return allowed.some((a) => a.id === v) ? v : fallback;
    } catch {
        return fallback;
    }
};
const write = (key, value) => {
    try {
        localStorage.setItem(key, value);
    } catch {
        /* the choice just does not stick */
    }
};

export const currentTheme = () => read(THEME_KEY, THEMES, "red");
export const currentMode = () => read(MODE_KEY, MODES, "system");

const dark = matchMedia("(prefers-color-scheme: dark)");

/** Put the chosen theme and light/dark scheme on <html>; the stylesheet does the rest. */
export function applyTheme() {
    const root = document.documentElement;
    const mode = currentMode();
    root.dataset.theme = currentTheme();
    root.dataset.scheme = mode === "system" ? (dark.matches ? "dark" : "light") : mode;
}

dark.addEventListener("change", applyTheme);
applyTheme();

/** Settings → Theme: pick a colour theme and whether to follow the system's light/dark. */
export function themeView() {
    const el = h("div", { class: "list page theme-page" });

    function draw() {
        const theme = currentTheme();
        const mode = currentMode();
        el.replaceChildren(
            h("h1", { class: "page-title" }, "Theme"),
            h("p", { class: "muted lede" }, "Applies to this browser only."),
            h(
                "section",
                { class: "panel" },
                h("h3", {}, "Appearance"),
                h(
                    "div",
                    { class: "segmented", role: "radiogroup" },
                    ...MODES.map((m) =>
                        h(
                            "button",
                            {
                                role: "radio",
                                "aria-checked": String(m.id === mode),
                                class: m.id === mode ? "on" : "",
                                onclick: () => {
                                    write(MODE_KEY, m.id);
                                    applyTheme();
                                    draw();
                                },
                            },
                            m.label,
                        ),
                    ),
                ),
            ),
            h(
                "section",
                { class: "panel" },
                h("h3", {}, "Style"),
                h(
                    "div",
                    { class: "swatches" },
                    ...THEMES.map((t) =>
                        h(
                            "button",
                            {
                                class: `swatch${t.id === theme ? " on" : ""}`,
                                "data-theme": t.id,
                                "data-scheme": document.documentElement.dataset.scheme,
                                role: "radio",
                                "aria-checked": String(t.id === theme),
                                title: t.label,
                                onclick: () => {
                                    write(THEME_KEY, t.id);
                                    applyTheme();
                                    draw();
                                },
                            },
                            h(
                                "span",
                                { class: "swatch-preview" },
                                h("span", { class: "sp-side" }, h("i"), h("i"), h("i"), h("i")),
                                h(
                                    "span",
                                    { class: "sp-main" },
                                    h("span", { class: "sp-title" }, "Aa"),
                                    h("span", { class: "sp-row sel" }),
                                    h("span", { class: "sp-row" }),
                                    h("span", { class: "sp-btn" }, "Button"),
                                ),
                            ),
                            h("span", { class: "swatch-name" }, t.label),
                            h("span", { class: "swatch-note" }, t.note),
                        ),
                    ),
                ),
            ),
        );
    }
    draw();
    return { el, reload() {}, destroy() {} };
}
