import { h } from "./dom.js";
import { openModal } from "./modal.js";

const mac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform ?? navigator.userAgent ?? "");
const MOD = mac ? "⌘" : "Ctrl";

/** Every keyboard shortcut, grouped. A key combination is a list of keys shown as caps. */
const GROUPS = [
    {
        title: "Anywhere",
        items: [
            [["/"], "Search the library"],
            [["Esc"], "Leave a field, close a dialog or menu, clear the selection"],
            [["?"], "Show this list"],
        ],
    },
    {
        title: "Song and album lists",
        items: [
            [["↑ ↓"], "Move the selection"],
            [["Shift", "↑ ↓"], "Extend the selection"],
            [["PgUp PgDn"], "Move a page"],
            [["Home End"], "First or last song"],
            [["Space"], "Add or remove the current song"],
            [[MOD, "A"], "Select every song in the list (also on album pages)"],
            [["Esc"], "Clear the selection"],
            [["E"], "Edit the selected songs in a table"],
        ],
    },
    {
        title: "With the mouse",
        items: [
            [["Click"], "Select a song"],
            [["Shift", "Click"], "Select a range"],
            [[MOD, "Click"], "Add or remove one song"],
            [["Right-click"], "Menu: go to album or artist, select around, MusicBrainz, copy"],
            [["Double-click"], "Open or close a folder in Directories"],
        ],
    },
    {
        title: "Menus and drop-downs",
        items: [
            [["↑ ↓"], "Move between entries"],
            [["Enter"], "Choose"],
            [["A–Z"], "Jump to an entry in a drop-down"],
        ],
    },
];

/** The shortcut sheet in a dialog. */
export function openShortcuts() {
    const modal = openModal({ title: "Keyboard shortcuts", wide: true });
    const cap = (k) => h("kbd", {}, k);
    modal.body.classList.add("shortcuts");
    modal.body.replaceChildren(
        h(
            "div",
            { class: "sc-grid" },
            ...GROUPS.map((g) =>
                h(
                    "section",
                    { class: "sc-group" },
                    h("h3", {}, g.title),
                    ...g.items.map(([keys, what]) =>
                        h(
                            "div",
                            { class: "sc-row" },
                            h("span", { class: "sc-keys" }, ...keys.map((k, i) => [i ? h("span", { class: "sc-plus" }, "+") : null, cap(k)])),
                            h("span", { class: "sc-what" }, what),
                        ),
                    ),
                ),
            ),
        ),
    );
    modal.footer.replaceChildren(
        h("span", { class: "muted modal-hint" }, "Press ? any time to open this"),
        h("span", { class: "spacer" }),
        h("button", { class: "primary", onclick: () => modal.close() }, "Done"),
    );
}
