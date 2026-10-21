import { api } from "./api.js";
import { h } from "./dom.js";
import { confirmDialog } from "./confirm.js";
import { icon } from "./icons.js";

const when = (iso) => new Date(`${iso}Z`).toLocaleString();
const fmtSize = (n) => `${(n / 1048576).toFixed(1)} MB`;

/** Files moved out of the library (removed duplicates): restore them or delete them for good. */
export function trashView({ toast }) {
    const el = h("div", { class: "list page trash" });

    async function load() {
        try {
            const batches = await api("/trash");
            if (!batches.length) {
                el.replaceChildren(
                    h("h1", { class: "page-title" }, "Trash"),
                    h(
                        "section",
                        { class: "panel empty-state" },
                        h("div", { class: "empty-icon" }, icon("trash")),
                        h("strong", {}, "The trash is empty"),
                        h("div", { class: "muted" }, "Files you remove as duplicates wait here until you delete them for good."),
                    ),
                );
                return;
            }
            el.replaceChildren(
                h("h1", { class: "page-title" }, "Trash"),
                h("p", { class: "muted lede" }, "Removed duplicates are kept here. Restore puts the files back where they were; Delete permanently cannot be undone."),
                ...batches.map((b) => {
                    const total = b.files.reduce((n, f) => n + f.size, 0);
                    return h(
                        "section",
                        { class: "panel" },
                        h(
                            "div",
                            { class: "trash-head" },
                            h("h3", {}, b.label || "Removed files"),
                            h("span", { class: "count-pill" }, `${b.files.length} file${b.files.length === 1 ? "" : "s"} · ${fmtSize(total)}`),
                        ),
                        h("div", { class: "muted" }, when(b.created_at)),
                        h("ul", { class: "paths" }, ...b.files.map((f) => h("li", { title: f.path }, f.path))),
                        h(
                            "div",
                            { class: "row" },
                            h(
                                "button",
                                {
                                    onclick: () =>
                                        act(
                                            `/trash/${b.batch}/restore`,
                                            "POST",
                                            (o) =>
                                                `Restored ${o.restored} file${o.restored === 1 ? "" : "s"}${o.errors.length ? `; ${o.errors.length} could not be restored: ${o.errors[0].error}` : ""}`,
                                            (o) => o.errors.length > 0,
                                        ),
                                },
                                "Restore",
                            ),
                            h(
                                "button",
                                {
                                    class: "danger",
                                    onclick: async () =>
                                        (await confirmDialog({
                                            title: "Delete permanently?",
                                            message: `${b.files.length} file${b.files.length === 1 ? "" : "s"} (${fmtSize(total)}) will be deleted from disk.`,
                                            detail: "This cannot be undone.",
                                            confirmLabel: "Delete permanently",
                                            danger: true,
                                        })) && act(`/trash/${b.batch}`, "DELETE", (o) => `Deleted ${o.deleted} file${o.deleted === 1 ? "" : "s"}`),
                                },
                                "Delete permanently",
                            ),
                        ),
                    );
                }),
            );
        } catch (err) {
            toast(err.message, true);
        }
    }

    async function act(path, method, message, isError = () => false) {
        try {
            const out = await api(path, { method });
            toast(message(out), isError(out));
            await load();
        } catch (err) {
            toast(err.message, true);
        }
    }

    load();
    return { el, reload: load, destroy() {} };
}
