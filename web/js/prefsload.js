import { api } from "./api.js";
import { prefs } from "./prefs.js";

/** Read the settings that change how the UI is worded; `overture:prefs` fires when one did. */
export async function loadPrefs() {
    try {
        const all = await api("/settings");
        const next = all.find((s) => s.key === "id3_version")?.value ?? "keep";
        if (next !== prefs.id3) {
            prefs.id3 = next;
            window.dispatchEvent(new Event("overture:prefs"));
        }
    } catch {
        /* the labels just stay as they were */
    }
}
