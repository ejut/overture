import { api } from "./api.js";
import { h } from "./dom.js";
import { describe } from "./jobs.js";
import { FIELDS, formatValue, parseValue } from "./logic.js";
import { openModal } from "./modal.js";
import { session } from "./session.js";

const COLUMNS_KEY = "overture.editColumns";
const DEFAULT_COLUMNS = ["title", "artists", "album", "album_artists", "genres", "date", "track_number", "disc_number"];
const WIDTHS_KEY = "overture.editWidths";
const DEFAULT_WIDTHS = {
    title: 220,
    artists: 160,
    album: 180,
    album_artists: 150,
    genres: 130,
    composers: 130,
    comment: 160,
    date: 96,
    track_number: 70,
    track_total: 70,
    disc_number: 70,
    disc_total: 70,
    compilation: 90,
    musicbrainz_recordingid: 260,
    musicbrainz_albumid: 260,
};
function savedWidths() {
    try {
        const saved = JSON.parse(localStorage.getItem(WIDTHS_KEY));
        if (saved && typeof saved === "object") return saved;
    } catch {
        /* the defaults */
    }
    return {};
}
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

function savedColumns() {
    try {
        const saved = JSON.parse(localStorage.getItem(COLUMNS_KEY));
        if (Array.isArray(saved) && saved.every((k) => FIELDS.some((f) => f.key === k))) return saved;
    } catch {
        /* the defaults */
    }
    return DEFAULT_COLUMNS;
}

/**
 * Edit songs in a dialog: a table with one row per song and a column per tag, plus a row on top that
 * sets a column for every song at once. Changed cells are marked; Apply writes the files now (Undo stays under
 * Changes → Applied), Stage keeps them for review. Opened from the right-click menu or with E.
 */
export function openEditDialog(selected, { toast }) {
    if (!session.canWrite) return toast("You cannot edit here.", true);
    const tracks = [...selected].sort((a, b) => (a.tags.disc_number ?? 0) - (b.tags.disc_number ?? 0) || (a.tags.track_number ?? 0) - (b.tags.track_number ?? 0) || a.path.localeCompare(b.path));
    if (!tracks.length) return toast("Select some songs first.", true);
    const modal = openModal({ title: tracks.length === 1 ? "Edit song" : `Edit ${tracks.length.toLocaleString()} songs`, wide: true, xl: true });
    let columns = savedColumns();
    const widths = savedWidths();
    const widthOf = (key) => Math.max(60, widths[key] ?? DEFAULT_WIDTHS[key] ?? 140);
    const edits = new Map(); // track id -> {field key -> text}
    const inputs = new Map(); // "id:key" -> input
    const error = h("div", { class: "err edit-error" });
    const hint = h("span", { class: "muted modal-hint" });
    const apply = h("button", { class: "primary", disabled: true }, "Apply");
    const stage = h("button", { disabled: true }, "Stage");
    const revert = h("button", { class: "link", disabled: true, onclick: () => revertAll() }, "Revert all");
    let busy = false;

    const current = (t, f) => formatValue(f, t.tags[f.key]);
    const changed = () => [...edits.values()].reduce((n, e) => n + Object.keys(e).length, 0);

    function refresh() {
        const n = changed();
        const songs = [...edits.values()].filter((e) => Object.keys(e).length).length;
        hint.textContent = n ? `${plural(n, "change")} in ${plural(songs, "song")}` : "No changes yet";
        apply.disabled = stage.disabled = busy || n === 0;
        revert.disabled = busy || n === 0;
    }

    function setCell(t, f, text) {
        const input = inputs.get(`${t.id}:${f.key}`);
        const was = current(t, f);
        const e = edits.get(t.id) ?? {};
        if (text === was) delete e[f.key];
        else e[f.key] = text;
        edits.set(t.id, e);
        if (input) {
            input.value = text;
            input.classList.toggle("dirty", text !== was);
        }
    }

    function revertAll() {
        edits.clear();
        for (const [k, input] of inputs) {
            const [id, key] = [Number(k.split(":")[0]), k.split(":")[1]];
            const t = tracks.find((x) => x.id === id);
            input.value = current(
                t,
                FIELDS.find((f) => f.key === key),
            );
            input.classList.remove("dirty");
        }
        bulk.forEach((i) => (i.value = ""));
        refresh();
    }

    // ---- the table ----
    const bulk = [];
    const wrap = h("div", { class: "edit-wrap" });
    function draw() {
        inputs.clear();
        bulk.length = 0;
        const shown = FIELDS.filter((f) => columns.includes(f.key));
        const grip = (f) => {
            const g = h("span", { class: "grip", title: "Drag to resize" });
            g.addEventListener("pointerdown", (e) => {
                e.preventDefault();
                g.setPointerCapture(e.pointerId);
                const startX = e.clientX;
                const start = widthOf(f.key);
                const move = (ev) => {
                    widths[f.key] = Math.max(60, Math.round(start + ev.clientX - startX));
                    cols.get(f.key).style.width = `${widths[f.key]}px`;
                };
                const up = () => {
                    g.removeEventListener("pointermove", move);
                    g.removeEventListener("pointerup", up);
                    try {
                        localStorage.setItem(WIDTHS_KEY, JSON.stringify(widths));
                    } catch {
                        /* just not remembered */
                    }
                };
                g.addEventListener("pointermove", move);
                g.addEventListener("pointerup", up);
            });
            return g;
        };
        const cols = new Map(shown.map((f) => [f.key, h("col", { style: `width:${widthOf(f.key)}px` })]));
        const colgroup = h("colgroup", {}, h("col", { style: "width:52px" }), ...cols.values());
        const head = h("tr", {}, h("th", { class: "edit-n" }, "#"), ...shown.map((f) => h("th", {}, f.label, grip(f))));
        const all = h(
            "tr",
            { class: "edit-all" },
            h("td", { class: "edit-n", title: "Type here to set a column for every song" }, "All"),
            ...shown.map((f) => {
                const mixed = new Set(tracks.map((t) => current(t, f))).size > 1;
                const input = h("input", { placeholder: mixed ? "‹mixed›" : current(tracks[0], f) || "set for all", "aria-label": `${f.label} for every song`, spellcheck: "false" });
                input.addEventListener("input", () => {
                    tracks.forEach((t) => setCell(t, f, input.value === "" ? current(t, f) : input.value));
                    refresh();
                });
                bulk.push(input);
                return h("td", {}, input);
            }),
        );
        const rows = tracks.map((t, r) =>
            h(
                "tr",
                {},
                h("td", { class: "edit-n", title: t.path }, String(r + 1)),
                ...shown.map((f) => {
                    const text = edits.get(t.id)?.[f.key] ?? current(t, f);
                    const input = h("input", { value: text, spellcheck: "false", "aria-label": `${f.label}, song ${r + 1}`, "data-r": r, "data-f": f.key });
                    input.classList.toggle("dirty", text !== current(t, f));
                    input.addEventListener("input", () => {
                        setCell(t, f, input.value);
                        refresh();
                    });
                    input.addEventListener("keydown", (e) => {
                        const to = { Enter: 1, ArrowDown: 1, ArrowUp: -1 }[e.key];
                        if (!to || (e.key !== "Enter" && (e.altKey || e.metaKey))) return;
                        const next = inputs.get(`${tracks[r + (e.shiftKey && e.key === "Enter" ? -1 : to)]?.id}:${f.key}`);
                        if (next) {
                            e.preventDefault();
                            next.focus();
                            next.select();
                        }
                    });
                    inputs.set(`${t.id}:${f.key}`, input);
                    return h("td", {}, input);
                }),
            ),
        );
        wrap.replaceChildren(h("table", { class: "edit-table" }, colgroup, h("thead", {}, head), h("tbody", {}, all, ...rows)));
        refresh();
    }

    // ---- the strip above: columns and quick tools ----
    const chips = h("div", { class: "edit-columns" });
    function drawChips() {
        chips.replaceChildren(
            h("span", { class: "muted" }, "Columns"),
            ...FIELDS.map((f) =>
                h(
                    "label",
                    { class: `edit-chip${columns.includes(f.key) ? " on" : ""}` },
                    h("input", {
                        type: "checkbox",
                        checked: columns.includes(f.key),
                        onchange: (e) => {
                            columns = FIELDS.filter((x) => (x.key === f.key ? e.target.checked : columns.includes(x.key))).map((x) => x.key);
                            try {
                                localStorage.setItem(COLUMNS_KEY, JSON.stringify(columns));
                            } catch {
                                /* just not remembered */
                            }
                            drawChips();
                            draw();
                        },
                    }),
                    f.label,
                ),
            ),
        );
    }
    const tools = h(
        "div",
        { class: "edit-tools" },
        h(
            "button",
            {
                title: "Number the songs 1…n in the order shown, and set the track total",
                onclick: () => {
                    const numberField = FIELDS.find((f) => f.key === "track_number");
                    const totalField = FIELDS.find((f) => f.key === "track_total");
                    tracks.forEach((t, i) => {
                        setCell(t, numberField, String(i + 1));
                        setCell(t, totalField, String(tracks.length));
                    });
                    if (!columns.includes("track_number") || !columns.includes("track_total")) {
                        columns = FIELDS.filter((f) => columns.includes(f.key) || f.key === "track_number" || f.key === "track_total").map((f) => f.key);
                        drawChips();
                    }
                    draw();
                },
            },
            "Number in order",
        ),
        h(
            "button",
            {
                title: "Remove spaces at the start and end of every value",
                onclick: () => {
                    for (const t of tracks)
                        for (const f of FIELDS) {
                            const text = edits.get(t.id)?.[f.key] ?? current(t, f);
                            const trimmed = text.replace(/\s+/g, " ").trim();
                            if (trimmed !== text) setCell(t, f, trimmed);
                        }
                    draw();
                },
            },
            "Tidy spaces",
        ),
    );

    // ---- writing ----
    function patches() {
        return tracks
            .filter((t) => Object.keys(edits.get(t.id) ?? {}).length)
            .map((t) => {
                const set = {};
                const clear = [];
                for (const [key, text] of Object.entries(edits.get(t.id))) {
                    const field = FIELDS.find((f) => f.key === key);
                    if (text.trim() === "") clear.push(key);
                    else set[key] = parseValue(field, text);
                }
                return { path: t.path, set, clear };
            });
    }

    async function submit(immediately) {
        busy = true;
        error.textContent = "";
        refresh();
        const label = tracks.length === 1 ? `Edit ${tracks[0].title || tracks[0].path.split("/").pop()}` : `Edit ${tracks.length} songs`;
        let cs;
        try {
            cs = await api("/changesets", { method: "POST", body: { label, patches: patches() } });
        } catch (err) {
            error.textContent = err.message;
            busy = false;
            refresh();
            return;
        }
        if (!immediately) {
            toast(`Staged changeset #${cs.id}. Review it under Changes → Staged.`);
            window.dispatchEvent(new Event("overture:badges"));
            modal.close();
            return;
        }
        apply.textContent = "Applying…";
        try {
            let job = await api(`/changesets/${cs.id}/apply`, { method: "POST" });
            while (job.status === "queued" || job.status === "running") {
                apply.textContent = job.total ? `Writing ${job.progress}/${job.total}…` : "Applying…";
                await wait(250);
                job = await api(`/jobs/${job.id}`);
            }
            const r = job.result ?? {};
            if (job.status !== "succeeded" || r.conflicts || r.failed) {
                error.textContent = `${describe(job)}. See Changes → Applied, changeset #${cs.id}.`;
                toast(`Changeset #${cs.id} was not fully applied`, true);
                apply.textContent = "Apply";
                busy = false;
                window.dispatchEvent(new Event("overture:changed"));
                refresh();
                return;
            }
            toast(`Applied ${plural(r.done, "file")}. Undo is under Changes → Applied (#${cs.id}).`);
            window.dispatchEvent(new Event("overture:changed"));
            window.dispatchEvent(new Event("overture:badges"));
            modal.close();
        } catch (err) {
            error.textContent = `${err.message}. The changes are staged as #${cs.id}.`;
            apply.textContent = "Apply";
            busy = false;
            refresh();
        }
    }
    apply.addEventListener("click", () => submit(true));
    stage.addEventListener("click", () => submit(false));

    modal.body.classList.add("edit-modal");
    modal.body.replaceChildren(h("div", { class: "edit-top" }, chips, tools), wrap, error);
    modal.footer.replaceChildren(hint, revert, h("span", { class: "spacer" }), stage, apply, h("button", { onclick: () => modal.close() }, "Close"));
    drawChips();
    draw();
    inputs.values().next().value?.focus();
}
