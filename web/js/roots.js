import { api } from "./api.js";

let roots = [];
let loaded = null;

/** Load the library folders once; resolves (never rejects) so views can wait for it before drawing paths. */
export function loadRoots() {
    loaded ??= api("/roots")
        .then((list) => {
            roots = [...list].sort((a, b) => b.length - a.length);
        })
        .catch(() => {
            loaded = null; // try again next time; paths are simply shown in full meanwhile
        });
    return loaded;
}

/** A path without the library folder it lives in: "/music/Band/LP" → "Band/LP". */
export function relativePath(path) {
    for (const root of roots) {
        const base = root.replace(/\/+$/, "");
        if (path === base) return "";
        if (path.startsWith(base + "/")) return path.slice(base.length + 1);
    }
    return path;
}
