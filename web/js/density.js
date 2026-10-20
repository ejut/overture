/** How much air the list rows get: compact (the default), normal or comfortable. Remembered per browser. */
export const DENSITIES = [
    { id: "compact", label: "Compact", extra: 0 },
    { id: "normal", label: "Normal", extra: 6 },
    { id: "comfortable", label: "Comfortable", extra: 14 },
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
