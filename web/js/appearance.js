/**
 * The look of the app: "plain" (light) or "plain-dark", switched from the sidebar. Remembered per browser; with
 * nothing saved it follows the system's light or dark setting. js/look.js applies the same choice before the page
 * paints, so keep the two in step.
 */
export const LOOKS = ["plain", "plain-dark"];

const KEY = "overture.look";

const systemLook = () => (globalThis.matchMedia?.("(prefers-color-scheme: dark)").matches ? "plain-dark" : "plain");

export function getLook() {
    try {
        const saved = localStorage.getItem(KEY);
        if (LOOKS.includes(saved)) return saved;
        if (saved === "classic") return "plain-dark"; // the old dark look
    } catch {
        /* storage unavailable: the system's choice */
    }
    return systemLook();
}

export function applyLook(id = getLook()) {
    const root = document.documentElement;
    root.dataset.look = id;
    root.style.colorScheme = id === "plain" ? "light" : "dark";
}

export function setLook(id) {
    try {
        localStorage.setItem(KEY, id);
    } catch {
        /* the choice just does not stick */
    }
    applyLook(id);
}

/** Switch between light and dark; returns the new look. */
export function toggleLook() {
    const next = getLook() === "plain" ? "plain-dark" : "plain";
    setLook(next);
    return next;
}
