import { h } from "./dom.js";

/** Sidebar structure: plain links and expandable categories. `admin` items are hidden from viewers. */
export const NAV = [
    { key: "overview", label: "Overview" },
    {
        key: "library",
        label: "Library",
        items: [
            { key: "artists", label: "Artists" },
            { key: "albums", label: "Albums", also: ["album"] },
            { key: "tracks", label: "Songs" },
            { key: "directories", label: "Directories" },
        ],
    },
    {
        key: "tools",
        label: "Tools",
        items: [
            { key: "audit", label: "Audit" },
            { key: "suggestions", label: "Matches", badge: "matches", also: ["match"] },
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

const STORE = "overture.nav";

function loadOpen() {
    try {
        return JSON.parse(localStorage.getItem(STORE) ?? "{}");
    } catch {
        return {};
    }
}

function saveOpen(open) {
    try {
        localStorage.setItem(STORE, JSON.stringify(open));
    } catch {
        /* a convenience only */
    }
}

/** Fill the sidebar element. The category holding the current page is always open; the others remember the user's choice. */
export function renderSidebar(el, canWrite, active, badges = {}) {
    const open = loadOpen();
    el.replaceChildren(
        ...visibleNav(canWrite).map((entry) => {
            if (!entry.items) return h("a", { href: `#/${entry.key}`, class: `top${entry.key === active ? " active" : ""}` }, entry.label);
            const holds = entry.items.some((i) => i.key === active);
            const body = h(
                "div",
                { class: "group-items" },
                ...entry.items.map((i) =>
                    h("a", { href: `#/${i.key}`, class: i.key === active ? "active" : "" }, i.label, badges[i.badge] > 0 ? h("span", { class: "count-badge" }, String(badges[i.badge])) : null),
                ),
            );
            const head = h("button", { class: "group-head", "aria-expanded": "false" }, h("span", { class: "chev" }, "▸"), entry.label);
            const group = h("div", { class: "group" }, head, body);
            const set = (value) => {
                group.classList.toggle("open", value);
                head.setAttribute("aria-expanded", String(value));
            };
            set(holds || open[entry.key] === true);
            head.addEventListener("click", () => {
                const value = !group.classList.contains("open");
                set(value);
                saveOpen({ ...loadOpen(), [entry.key]: value });
            });
            return group;
        }),
    );
}
