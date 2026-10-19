// Column layout for list views: order, width and visibility. Pure functions (no DOM), unit-tested.

export const MIN_WIDTH = 40;

/**
 * Merge the column definitions with a saved layout [{id, width, visible}]. Saved order wins;
 * columns the save does not know about (new in a release) are appended; unknown ids are dropped.
 * A definition's `hidden: true` makes it hidden until the user turns it on.
 */
export function resolveLayout(defs, saved) {
    const byId = new Map(defs.map((d) => [d.id, d]));
    const out = [];
    const seen = new Set();
    for (const s of Array.isArray(saved) ? saved : []) {
        const d = byId.get(s?.id);
        if (!d || seen.has(d.id)) continue;
        seen.add(d.id);
        out.push({
            id: d.id,
            width: clampWidth(s.width, d.width),
            visible: typeof s.visible === "boolean" ? s.visible : !d.hidden,
        });
    }
    for (const d of defs) if (!seen.has(d.id)) out.push({ id: d.id, width: d.width, visible: !d.hidden });
    if (!out.some((c) => c.visible)) return defs.map((d) => ({ id: d.id, width: d.width, visible: !d.hidden }));
    return out;
}

function clampWidth(w, fallback) {
    return Number.isFinite(w) ? Math.max(MIN_WIDTH, Math.round(w)) : fallback;
}

/** Move column `id` so it sits before `beforeId` (or last when null). Returns a new layout. */
export function moveColumn(layout, id, beforeId) {
    if (id === beforeId) return layout;
    const moving = layout.find((c) => c.id === id);
    if (!moving) return layout;
    const rest = layout.filter((c) => c.id !== id);
    const at = beforeId == null ? rest.length : rest.findIndex((c) => c.id === beforeId);
    rest.splice(at < 0 ? rest.length : at, 0, moving);
    return rest;
}

/** Show or hide a column; the last visible column cannot be hidden. */
export function setVisible(layout, id, visible) {
    if (!visible && layout.filter((c) => c.visible).length <= 1) return layout;
    return layout.map((c) => (c.id === id ? { ...c, visible } : c));
}

export function setWidth(layout, id, width) {
    return layout.map((c) => (c.id === id ? { ...c, width: Math.max(MIN_WIDTH, Math.round(width)) } : c));
}
