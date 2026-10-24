import { h } from "./dom.js";

let current = null;

export function closeContextMenu() {
    if (!current) return;
    current.el.remove();
    document.removeEventListener("mousedown", current.outside, true);
    document.removeEventListener("keydown", current.keys, true);
    window.removeEventListener("blur", closeContextMenu);
    window.removeEventListener("resize", closeContextMenu);
    window.removeEventListener("scroll", current.scroll, true);
    current = null;
}

/**
 * A right-click menu at the pointer. `items` are
 *   {label, onclick, hint?, disabled?, danger?}  an entry,
 *   {heading: text}                              a small caption,
 *   "-"                                          a divider.
 * Arrow keys move, Enter chooses, Esc or a click elsewhere closes it. Falsy entries are skipped, and
 * dividers are dropped where they would sit first, last or twice in a row.
 */
export function showContextMenu(x, y, items) {
    closeContextMenu();
    const clean = [];
    for (const item of items.filter(Boolean)) {
        if (item === "-" && (!clean.length || clean.at(-1) === "-")) continue;
        clean.push(item);
    }
    while (clean.at(-1) === "-") clean.pop();
    if (!clean.length) return;

    const nodes = [];
    const rows = clean.map((item) => {
        if (item === "-") return h("div", { class: "cm-sep", role: "separator" });
        if (item.heading) return h("div", { class: "cm-heading" }, item.heading);
        const node = h(
            "div",
            {
                class: `cm-item${item.disabled ? " off" : ""}${item.danger ? " danger" : ""}`,
                role: "menuitem",
                "aria-disabled": item.disabled ? "true" : null,
                onclick: () => {
                    if (item.disabled) return;
                    closeContextMenu();
                    item.onclick?.();
                },
            },
            h("span", { class: "cm-label" }, item.label),
            item.hint ? h("span", { class: "cm-hint" }, item.hint) : null,
        );
        nodes.push(node);
        return node;
    });
    const el = h("div", { class: "cm", role: "menu" }, ...rows);
    document.body.append(el);
    el.style.left = `${Math.max(8, Math.min(x, window.innerWidth - el.offsetWidth - 8))}px`;
    el.style.top = `${Math.max(8, Math.min(y, window.innerHeight - el.offsetHeight - 8))}px`;

    let at = -1;
    const mark = () => nodes.forEach((n, i) => n.classList.toggle("hot", i === at));
    nodes.forEach((n, i) => n.addEventListener("mousemove", () => at !== i && ((at = i), mark())));
    const outside = (e) => !el.contains(e.target) && closeContextMenu();
    const keys = (e) => {
        const enabled = nodes.map((n, i) => (n.classList.contains("off") ? -1 : i)).filter((i) => i >= 0);
        if (e.key === "Escape" || e.key === "Tab") closeContextMenu();
        else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            const dir = e.key === "ArrowDown" ? 1 : -1;
            const pos = enabled.indexOf(at);
            at = enabled[(pos + dir + enabled.length) % enabled.length] ?? -1;
            mark();
        } else if (e.key === "Enter" && at >= 0) nodes[at].click();
        else return;
        e.preventDefault();
        e.stopPropagation();
    };
    const scroll = (e) => !el.contains(e.target) && closeContextMenu();
    document.addEventListener("mousedown", outside, true);
    document.addEventListener("keydown", keys, true);
    window.addEventListener("blur", closeContextMenu);
    window.addEventListener("resize", closeContextMenu);
    window.addEventListener("scroll", scroll, true);
    current = { el, outside, keys, scroll };
}

/** Copy text to the clipboard; resolves true when it worked. */
export async function copyText(text) {
    try {
        await navigator.clipboard.writeText(text);
        return true;
    } catch {
        return false;
    }
}
