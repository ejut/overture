/** How much air the list rows get: compact (the default), normal or comfortable. Remembered per browser. */
export const DENSITIES = [
    { id: "compact", label: "Compact", extra: 0, card: 140 },
    { id: "normal", label: "Normal", extra: 6, card: 170 },
    { id: "comfortable", label: "Comfortable", extra: 14, card: 215 },
];

const KEY = "overture.density";
let current = "compact";
try {
    const saved = localStorage.getItem(KEY);
    if (DENSITIES.some((d) => d.id === saved)) current = saved;
} catch {
    /* storage unavailable: compact */
}

export const getDensity = () => current;

/** Extra pixels added to every row's height at the current density. */
export const rowExtra = () => DENSITIES.find((d) => d.id === current).extra;

/** Width of an album card at the current density. */
export const cardWidth = () => DENSITIES.find((d) => d.id === current).card;

export function setDensity(id) {
    if (!DENSITIES.some((d) => d.id === id) || id === current) return;
    current = id;
    try {
        localStorage.setItem(KEY, id);
    } catch {
        /* the choice just does not stick */
    }
    window.dispatchEvent(new Event("overture:density"));
}

/** Album covers in the leftmost column of the song tables: off by default. Remembered per browser. */
const COVERS_KEY = "overture.covers";
let covers = false;
try {
    covers = localStorage.getItem(COVERS_KEY) === "1";
} catch {
    /* storage unavailable: off */
}
export const getCovers = () => covers;
export function setCovers(on) {
    covers = on;
    try {
        localStorage.setItem(COVERS_KEY, on ? "1" : "0");
    } catch {
        /* the choice just does not stick */
    }
    window.dispatchEvent(new Event("overture:density")); // the song tables redraw with taller rows
}

/** Alternating row colours (instead of hairline dividers): off by default. Remembered per browser. */
const STRIPES_KEY = "overture.stripes";
let stripes = false;
try {
    stripes = localStorage.getItem(STRIPES_KEY) === "1";
} catch {
    /* storage unavailable: off */
}
const paintStripes = () => globalThis.document?.documentElement.classList.toggle("striped", stripes);
paintStripes();

export const getStripes = () => stripes;

export function setStripes(on) {
    stripes = on;
    paintStripes();
    try {
        localStorage.setItem(STRIPES_KEY, on ? "1" : "0");
    } catch {
        /* the choice just does not stick */
    }
}
