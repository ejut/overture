// Tiny DOM helper. Always builds text nodes, never HTML: tag values come from files and
// must never be interpreted as markup.
const PROPS = new Set(["value", "checked", "disabled", "indeterminate", "type", "title"]);

export function h(tag, props = {}, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
        if (v == null || v === false) continue;
        if (k === "class") el.className = v;
        else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
        else if (PROPS.has(k)) el[k] = v;
        else el.setAttribute(k, v === true ? "" : v);
    }
    append(el, kids);
    return el;
}

export function append(el, kids) {
    for (const kid of kids.flat(Infinity)) {
        if (kid == null || kid === false) continue;
        el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
}

/** Replace an element's children. Unlike the DOM's replaceChildren, null and false entries are skipped (not printed as text). */
export function fill(el, ...kids) {
    el.replaceChildren();
    return append(el, kids);
}
