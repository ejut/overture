import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { confirmDialog } from "./confirm.js";
import { session } from "./session.js";
import { CHANGE_BUCKETS, baseName, bucketOf, dirName, describeValue, splitMiddle, splitPathMiddle } from "./logic.js";

const PAGE = 100;

const EMPTY = {
    staged: "No staged changes. Select tracks, edit fields and stage.",
    applied: "Nothing has been applied yet.",
    undone: "Nothing has been undone.",
};

/** The changesets of one status group (staged, applied or undone): review the diff, apply, undo or discard. */
export function changesView(selectedId, { toast, jobs, bucket }) {
    const list = h("div", { class: "cs-list" });
    const detail = h("div", { class: "detail" }, h("div", { class: "empty" }, "Select a changeset."));
    const el = h("div", { class: "split changes-page" }, list, detail);
    let current = selectedId ?? null;

    async function loadList() {
        try {
            const sets = await api(`/changesets${qs({ limit: 100 })}${CHANGE_BUCKETS[bucket].map((st) => `&status=${st}`).join("")}`);
            list.replaceChildren(...(sets.length ? sets.map(listItem) : [h("div", { class: "empty" }, EMPTY[bucket])]));
            if (current == null && sets.length) open(sets[0].id);
        } catch (err) {
            toast(err.message, true);
        }
    }

    function listItem(cs) {
        return h(
            "div",
            {
                class: `cs ${cs.id === current ? "sel" : ""}`,
                onclick: () => (location.hash = `#/${bucket}?id=${cs.id}`),
            },
            h("div", { class: "cs-title" }, cs.label || `Changeset #${cs.id}`),
            h(
                "div",
                { class: "cs-sub" },
                h("span", { class: `status-pill s-${cs.status}` }, cs.status),
                h("span", { class: "muted" }, `#${cs.id} · ${total(cs.counts)} file${total(cs.counts) === 1 ? "" : "s"}`),
            ),
        );
    }

    const total = (counts) => Object.values(counts).reduce((a, b) => a + b, 0);

    async function open(id) {
        current = id;
        list.querySelectorAll(".cs").forEach((n) => n.classList.remove("sel"));
        try {
            const cs = await api(`/changesets/${id}`);
            if (bucketOf(cs.status) !== bucket) {
                location.hash = `#/${bucketOf(cs.status)}?id=${id}`; // it moved on (applied, undone): follow it
                return;
            }
            const body = h("tbody");
            const more = h("button", {}, "Load more");
            let after = 0;
            let first = true;

            const loadItems = async () => {
                const page = await api(`/changesets/${id}/items${qs({ after, limit: PAGE })}`);
                body.append(...page.items.map(itemRow));
                after = page.next_after ?? 0;
                more.style.display = page.next_after ? "" : "none";
                if (first && !page.items.length) body.append(h("tr", {}, h("td", { colspan: 3, class: "empty" }, "No items.")));
                first = false;
            };
            more.addEventListener("click", () => loadItems().catch((e) => toast(e.message, true)));

            detail.replaceChildren(
                header(cs),
                h(
                    "table",
                    { class: "grid fixed rounded" },
                    h("colgroup", {}, h("col", { style: "width:34%" }), h("col"), h("col", { style: "width:110px" })),
                    h("thead", {}, h("tr", {}, h("th", {}, "File"), h("th", {}, "Changes"), h("th", {}, "Status"))),
                    body,
                ),
                h("div", { class: "foot" }, more),
            );
            await loadItems();
            loadList();
        } catch (err) {
            toast(err.message, true);
        }
    }

    function header(cs) {
        const c = cs.counts;
        const open_ = (c.pending ?? 0) + (c.conflict ?? 0) + (c.failed ?? 0);
        const undoable = (c.applied ?? 0) + (c.undo_conflict ?? 0);
        const run = (kind) => async () => {
            try {
                jobs.track(await api(`/changesets/${cs.id}/${kind}`, { method: "POST" }));
            } catch (err) {
                toast(err.message, true);
            }
        };
        const discard = async () => {
            if (
                !(await confirmDialog({
                    title: "Discard changeset?",
                    message: `“${cs.label || `Changeset #${cs.id}`}” (#${cs.id}) will be removed. Nothing has been written to your files, so nothing else changes.`,
                    confirmLabel: "Discard",
                    danger: true,
                }))
            )
                return;
            try {
                await api(`/changesets/${cs.id}`, { method: "DELETE" });
                current = null;
                detail.replaceChildren(h("div", { class: "empty" }, "Select a changeset."));
                window.dispatchEvent(new Event("overture:badges"));
                if (location.hash.startsWith(`#/${bucket}?`)) location.hash = `#/${bucket}`;
                else loadList();
            } catch (err) {
                toast(err.message, true);
            }
        };
        return h(
            "div",
            { class: "bar" },
            h(
                "div",
                { class: "cs-head" },
                h("h2", {}, cs.label || `Changeset #${cs.id}`),
                h(
                    "div",
                    { class: "cs-sub" },
                    h("span", { class: `status-pill s-${cs.status}` }, cs.status),
                    h("span", { class: "muted" }, `#${cs.id}`),
                    ...Object.entries(c).map(([k, v]) => h("span", { class: `count-pill s-${k}` }, `${v} ${k}`)),
                ),
            ),
            h("span", { class: "spacer" }),
            session.canWrite && open_ ? h("button", { class: "primary", onclick: run("apply") }, "Apply") : null,
            session.canWrite && undoable ? h("button", { onclick: run("undo") }, "Undo") : null,
            session.canWrite && cs.status === "staged" && !undoable ? h("button", { class: "danger", onclick: discard }, "Discard") : null,
        );
    }

    // Cover edits are image ids; show the images (the old one is only available after apply).
    function coverCell(sha, cls) {
        if (!sha) return h("span", { class: cls }, "none");
        return h("img", {
            class: "thumb",
            alt: sha.slice(0, 8),
            title: sha,
            src: `/api/artwork/${sha}?size=64`,
            onerror: (e) => e.target.replaceWith(h("span", { class: cls }, sha.slice(0, 8))),
        });
    }

    // Long names are cut in the middle ("Some long na…ame.mp3") so the ending stays readable.
    function middle([head, tail], cls = "") {
        return h("div", { class: `mid ${cls}` }, h("span", { class: "mid-head" }, head), tail ? h("span", { class: "mid-tail" }, tail) : null);
    }

    function itemRow(item) {
        const fields = Object.keys(item.patch);
        return h(
            "tr",
            {},
            h("td", { title: item.path }, middle(splitMiddle(baseName(item.path))), middle(splitPathMiddle(dirName(item.path)), "muted")),
            h(
                "td",
                { class: "wrap" },
                ...fields.map((f) =>
                    h(
                        "div",
                        {},
                        h("span", { class: "diff-field" }, `${f}: `),
                        f === "cover"
                            ? [coverCell(item.before[f], "old"), " → ", coverCell(item.patch[f], "new")]
                            : [h("span", { class: "old" }, describeValue(item.before[f])), " → ", h("span", { class: "new" }, describeValue(item.patch[f]))],
                    ),
                ),
                item.error ? h("div", { class: "err" }, item.error) : null,
                !fields.length ? h("span", { class: "muted" }, "no change") : null,
            ),
            h("td", {}, h("span", { class: `status-pill s-${item.status}` }, item.status)),
        );
    }

    loadList();
    if (current != null) open(current);
    return {
        el,
        reload: () => {
            loadList();
            if (current != null) open(current);
        },
        destroy() {},
    };
}
