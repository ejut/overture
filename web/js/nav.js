import { h } from "./dom.js";
import { icon } from "./icons.js";
import { getLook, toggleLook } from "./appearance.js";

/** Sidebar structure: plain links and expandable categories. `admin` items only show while signed in. */
export const NAV = [
    { key: "overview", label: "Overview" },
    {
        key: "library",
        label: "Library",
        items: [
            { key: "artists", label: "Artists" },
            { key: "albums", label: "Albums", also: ["album"] },
            { key: "tracks", label: "Songs", icon: "songs" },
            { key: "directories", label: "Directories" },
        ],
    },
    {
        key: "tools",
        label: "Tools",
        items: [
            { key: "audit", label: "Audit" },
            { key: "organize", label: "Organize", icon: "organize" },
            { key: "suggestions", label: "Matches", icon: "matches", badge: "matches", also: ["match"] },
        ],
    },
    {
        key: "changes",
        label: "Changes",
        items: [
            { key: "staged", label: "Staged", badge: "staged", also: ["changes"] },
            { key: "applied", label: "Applied" },
            { key: "undone", label: "Undone" },
        ],
    },
    {
        key: "system",
        label: "System",
        items: [
            { key: "status", label: "Status", admin: true },
            { key: "jobs", label: "Jobs" },
            { key: "trash", label: "Trash", admin: true },
        ],
    },
    {
        key: "settings",
        label: "Settings",
        items: [
            { key: "settings/library", label: "Library", admin: true },
            { key: "settings/safety", label: "Safety", admin: true },
            { key: "settings/integrations", label: "Integrations", admin: true },
            { key: "appearance", label: "Appearance", toggle: true }, // not a page: switches light and dark
            { key: "settings/accounts", label: "Accounts" },
        ],
    },
];

/** The sidebar for this role: admin-only entries dropped, and categories left empty dropped. */
export function visibleNav(canWrite) {
    const keep = (e) => canWrite || !e.admin;
    return NAV.filter(keep)
        .map((e) => (e.items ? { ...e, items: e.items.filter(keep) } : e))
        .filter((e) => !e.items || e.items.length);
}

/** The nav item a route belongs to: `settings/safety`, `albums` for the album page, … */
export function activeKey(name, id) {
    if (name === "account") return "settings/accounts";
    if (name === "settings") return `settings/${id || "library"}`;
    for (const entry of NAV) {
        for (const item of entry.items ?? [entry]) {
            if (item.key === name || item.also?.includes(name)) return item.key;
        }
    }
    return name;
}

/** Settings pages share names with other pages ("Library"), so their icon is the last part of the key. */
const iconName = (item) => item.icon ?? item.key.split("/").pop();

/** Fill the sidebar element: Overview, then a header per category with its pages beneath. */
export function renderSidebar(el, canWrite, active, badges = {}) {
    const lookToggle = (i) => {
        const state = h("span", { class: "nav-state" });
        const btn = h("a", { href: "#", role: "button", class: "nav-toggle", "data-label": i.label }, icon(iconName(i)), h("span", { class: "label" }, i.label), state);
        const draw = () => {
            const dark = getLook() === "plain-dark";
            state.textContent = dark ? "Dark" : "Light";
            btn.title = dark ? "Switch to the light look" : "Switch to the dark look";
            btn.setAttribute("aria-pressed", String(dark));
        };
        btn.addEventListener("click", (e) => {
            e.preventDefault();
            toggleLook();
            draw();
        });
        draw();
        return btn;
    };
    const link = (i) =>
        i.toggle
            ? lookToggle(i)
            : h(
                  "a",
                  { href: `#/${i.key}`, class: i.key === active ? "active" : "", "data-label": i.label },
                  icon(iconName(i)),
                  h("span", { class: "label" }, i.label),
                  badges[i.badge] > 0 ? h("span", { class: "count-badge" }, String(badges[i.badge])) : null,
              );
    el.replaceChildren(
        ...el.querySelectorAll("#sidetoggle"), // the fold button stays at the top
        ...visibleNav(canWrite).map((entry) => {
            if (!entry.items)
                return h(
                    "a",
                    { href: `#/${entry.key}`, class: `top${entry.key === active ? " active" : ""}`, "data-label": entry.label },
                    icon(iconName(entry)),
                    h("span", { class: "label" }, entry.label),
                );
            return h("div", { class: "group" }, h("div", { class: "group-head" }, entry.label), h("div", { class: "group-items" }, ...entry.items.map(link)));
        }),
    );
}

const FOLD_KEY = "overture.sidebarCollapsed";

/** Whether the sidebar was left folded to its icons (remembered per browser). */
export function readSidebarFolded() {
    try {
        return localStorage.getItem(FOLD_KEY) === "1";
    } catch {
        return false;
    }
}

/**
 * Fold the sidebar down to its icons and back, with `button` as the switch. Folded, hovering or
 * focusing an entry shows its name in a small pop-up beside it.
 */
export function sidebarFold(el, button) {
    const tip = h("div", { id: "side-tip", hidden: true });
    document.body.append(tip);
    const apply = (folded) => {
        el.classList.toggle("folded", folded);
        button.setAttribute("aria-expanded", String(!folded));
        button.title = folded ? "Expand the sidebar" : "Collapse the sidebar";
        tip.hidden = true;
        try {
            localStorage.setItem(FOLD_KEY, folded ? "1" : "0");
        } catch {
            /* the sidebar just opens expanded next time */
        }
    };
    const showTip = (e) => {
        const link = e.target.closest?.("a[data-label]");
        if (!link || !el.classList.contains("folded")) return;
        const r = link.getBoundingClientRect();
        tip.textContent = link.dataset.label;
        tip.style.left = `${r.right + 8}px`;
        tip.style.top = `${r.top + r.height / 2}px`;
        tip.hidden = false;
    };
    const hideTip = () => (tip.hidden = true);
    el.addEventListener("mouseover", showTip);
    el.addEventListener("focusin", showTip);
    el.addEventListener("mouseleave", hideTip);
    el.addEventListener("focusout", hideTip);
    el.addEventListener("click", hideTip);
    button.addEventListener("click", () => apply(!el.classList.contains("folded")));
    apply(readSidebarFolded());
}
