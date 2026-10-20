import { h } from "./dom.js";
import { icon } from "./icons.js";

/** Sidebar structure: plain links and expandable categories. `admin` items are hidden from viewers. */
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
    const link = (i) =>
        h("a", { href: `#/${i.key}`, class: i.key === active ? "active" : "" }, icon(iconName(i)), i.label, badges[i.badge] > 0 ? h("span", { class: "count-badge" }, String(badges[i.badge])) : null);
    el.replaceChildren(
        ...visibleNav(canWrite).map((entry) => {
            if (!entry.items) return h("a", { href: `#/${entry.key}`, class: `top${entry.key === active ? " active" : ""}` }, icon(iconName(entry)), entry.label);
            return h("div", { class: "group" }, h("div", { class: "group-head" }, entry.label), h("div", { class: "group-items" }, ...entry.items.map(link)));
        }),
    );
}
