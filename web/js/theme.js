import { h } from "./dom.js";

/** Colour themes: the accent for light and dark, and (for Spotify) its own dark surfaces. */
export const THEMES = [
    { id: "apple", label: "Apple red", light: "#fa243c", dark: "#ff4258" },
    { id: "spotify", label: "Spotify green", light: "#169c46", dark: "#1ed760" },
    { id: "ocean", label: "Ocean blue", light: "#0071e3", dark: "#2f9bff" },
    { id: "violet", label: "Violet", light: "#8944ab", dark: "#bf5af2" },
    { id: "sunset", label: "Sunset orange", light: "#d9660a", dark: "#ff9f0a" },
];
export const MODES = [
    { id: "system", label: "Match my system" },
    { id: "light", label: "Light" },
    { id: "dark", label: "Dark" },
];

const THEME_KEY = "overture.theme";
const MODE_KEY = "overture.mode";

const read = (key, allowed, fallback) => {
    try {
        const v = localStorage.getItem(key);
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

export const currentTheme = () => read(THEME_KEY, THEMES, "apple");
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
                h("h3", {}, "Colour"),
                h(
                    "div",
                    { class: "swatches" },
                    ...THEMES.map((t) =>
                        h(
                            "button",
                            {
                                class: `swatch${t.id === theme ? " on" : ""}`,
                                role: "radio",
                                "aria-checked": String(t.id === theme),
                                title: t.label,
                                onclick: () => {
                                    write(THEME_KEY, t.id);
                                    applyTheme();
                                    draw();
                                },
                            },
                            h("span", { class: "swatch-dots" }, h("span", { class: "swatch-dot", style: `background:${t.light}` }), h("span", { class: "swatch-dot", style: `background:${t.dark}` })),
                            h("span", { class: "swatch-name" }, t.label),
                        ),
                    ),
                ),
            ),
        );
    }
    draw();
    return { el, reload() {}, destroy() {} };
}
