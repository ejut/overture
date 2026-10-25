import { api, qs } from "./api.js";
import { fill, h } from "./dom.js";
import { icon } from "./icons.js";
import { describeValue, baseName } from "./logic.js";
import { loadRoots, relativePath } from "./roots.js";
import { session } from "./session.js";
import { OPERATIONS } from "./tools.js";

/**
 * Organize: tools that change many songs at once, with a preview before anything is staged.
 *
 * The page is built to grow. Its parts:
 *   - the rail (left) lists the tools, grouped; `PLANNED` holds the bigger features that are not built yet,
 *     each with a short plan, so the roadmap is visible where the features will live;
 *   - the workspace (right) shows one tool: *scope* (which songs), *settings* (the tool's form) and *preview*
 *     (what would change, from POST /ops/{name}/preview, staged nothing), then Stage;
 *   - a tool is an entry of `OPERATIONS` in tools.js (a form and a function turning it into API params,
 *     run by src/overture/ops). To add one, add it there and in ops/stage.py; this page picks it up.
 */

const GROUPS = ["Tags", "Files"];

/** Features that are not built yet, with what they should do. Shown in the rail as "Coming up". */
const PLANNED = [
    {
        id: "layout",
        title: "Library layout",
        blurb: "Design how the whole library is laid out on disk, and see every move before it happens.",
        plan: [
            "Layout presets (Artist/Album, Artist/Year - Album, compilations and soundtracks apart) and your own templates",
            "A tree preview of the whole library: what moves where, which folders appear and disappear",
            "Conflict list: two files wanting one name, files outside the library roots, long or illegal names",
            "Apply as one changeset, undoable; Navidrome rescan afterwards",
        ],
    },
    {
        id: "rules",
        title: "Tidy rules",
        blurb: "Rules that clean tags the same way every time.",
        plan: [
            "Built-in rules: trim spaces, “feat.” in titles versus artists, “The” prefixes, Unicode quotes, capitalisation of small words",
            "Genre mapping (several spellings into one) with a list of every genre you use",
            "Your own rules (find, replace, condition), ordered, switchable, with a dry run over the whole library",
        ],
    },
    {
        id: "recipes",
        title: "Recipes",
        blurb: "Save a chain of tools and run it on any scope.",
        plan: ["Save the settings of a tool, or a sequence of tools, under a name", "Run a recipe on the selection, a folder or the library, with one combined preview", "Share recipes as files"],
    },
    {
        id: "inbox",
        title: "Inbox",
        blurb: "A folder where new music arrives and gets organised.",
        plan: ["Watch an incoming folder", "Identify (AcoustID / MusicBrainz), tidy and file each album into the library", "Review queue for what could not be decided"],
    },
];

const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

export function organizeView({ toast, selection }) {
    const operations = Object.entries(OPERATIONS).map(([id, op]) => ({ id, ...op }));
    const el = h("div", { class: "pane organize" });
    const rail = h("nav", { class: "org-rail", "aria-label": "Tools" });
    const work = h("div", { class: "org-work" });
    let current = operations[0].id;
    let scope = { kind: selection.size ? "selection" : "library", folder: "" };
    let ids = []; // the songs in scope
    let scopeTotal = 0;
    let scopeNote = "";
    let folders = []; // [{path, tracks}] for the folder scope
    let form = null; // the current tool's form
    let previewTimer = 0;
    let previewRun = 0;
    let busy = false;

    // ---- the rail ----

    function drawRail() {
        const item = (op) =>
            h(
                "button",
                { class: `org-tool${op.id === current ? " on" : ""}`, onclick: () => choose(op.id) },
                h("span", { class: "org-tool-name" }, op.title),
                h("span", { class: "org-tool-blurb" }, op.blurb),
            );
        rail.replaceChildren(
            ...GROUPS.flatMap((g) => [h("div", { class: "org-group" }, g), ...operations.filter((o) => o.group === g).map(item)]),
            h("div", { class: "org-group" }, "Coming up"),
            ...PLANNED.map((p) =>
                h(
                    "button",
                    { class: `org-tool planned${p.id === current ? " on" : ""}`, onclick: () => choose(p.id) },
                    h("span", { class: "org-tool-name" }, p.title, h("span", { class: "org-soon" }, "soon")),
                    h("span", { class: "org-tool-blurb" }, p.blurb),
                ),
            ),
        );
    }

    // ---- scope: which songs ----

    async function resolveScope() {
        const mine = ++scopeRun;
        scopeNote = "";
        if (scope.kind === "selection") {
            ids = selection.tracks.map((t) => t.id);
            scopeTotal = ids.length;
        } else {
            try {
                const out = await api(`/ops/scope${qs({ folder: scope.kind === "folder" ? scope.folder || "/nonexistent" : undefined })}`);
                if (mine !== scopeRun) return;
                ids = out.ids;
                scopeTotal = out.total;
                if (out.truncated) scopeNote = `Only the first ${out.ids.length.toLocaleString()} of ${out.total.toLocaleString()} songs are taken in one go.`;
            } catch (err) {
                ids = [];
                scopeTotal = 0;
                scopeNote = err.message;
            }
        }
        drawScope();
        schedulePreview();
    }
    let scopeRun = 0;

    const scopeBox = h("section", { class: "org-card" });
    function drawScope() {
        const tab = (kind, label) =>
            h(
                "button",
                {
                    type: "button",
                    role: "radio",
                    "aria-checked": String(scope.kind === kind),
                    class: scope.kind === kind ? "on" : "",
                    onclick: () => {
                        scope = { ...scope, kind };
                        if (kind === "folder" && !scope.folder && folders.length) scope.folder = folders[0].path;
                        drawScope();
                        resolveScope();
                    },
                },
                label,
            );
        const folderPick =
            scope.kind === "folder"
                ? h(
                      "select",
                      { "aria-label": "Folder", onchange: (e) => ((scope.folder = e.target.value), resolveScope()) },
                      ...(folders.length ? folders : [{ path: "", tracks: 0 }]).map((f) =>
                          h("option", { value: f.path, selected: f.path === scope.folder }, f.path ? `${relativePath(f.path) || f.path}  (${f.tracks})` : "No folders yet"),
                      ),
                  )
                : null;
        fill(
            scopeBox,
            h("div", { class: "org-card-head" }, h("h3", {}, "Songs"), h("span", { class: "org-count" }, plural(scopeTotal, "song"))),
            h(
                "div",
                { class: "segmented", role: "radiogroup", "aria-label": "Songs to work on" },
                tab("selection", `Selected (${selection.size})`),
                tab("folder", "A folder"),
                tab("library", "Whole library"),
            ),
            folderPick,
            scope.kind === "selection" && !selection.size
                ? h("div", { class: "muted org-hint" }, "Nothing is selected. Select songs in Songs, Albums or Directories (they stay selected), or choose a folder or the whole library.")
                : null,
            scopeNote ? h("div", { class: "org-warn" }, scopeNote) : null,
        );
    }

    // ---- the tool: settings and preview ----

    const settingsBox = h("section", { class: "org-card" });
    const previewBox = h("section", { class: "org-card org-preview" });
    const actions = h("div", { class: "org-actions" });
    const error = h("div", { class: "err" });

    function drawTool() {
        const planned = PLANNED.find((p) => p.id === current);
        if (planned) return drawPlanned(planned);
        const op = OPERATIONS[current];
        form = op.form();
        const wrap = h("div", { class: "tool-body" }, ...form.els);
        wrap.addEventListener("input", schedulePreview);
        wrap.addEventListener("change", schedulePreview);
        fill(settingsBox, h("div", { class: "org-card-head" }, h("h3", {}, "Settings")), wrap);
        fill(work, h("header", { class: "org-title" }, h("h2", {}, op.title), h("p", { class: "muted" }, op.blurb)), scopeBox, settingsBox, previewBox, actions, error);
        drawActions();
        schedulePreview();
    }

    function drawPlanned(p) {
        form = null;
        fill(
            work,
            h("header", { class: "org-title" }, h("h2", {}, p.title, h("span", { class: "org-soon big" }, "not built yet")), h("p", { class: "muted" }, p.blurb)),
            h("section", { class: "org-card" }, h("div", { class: "org-card-head" }, h("h3", {}, "What it should do")), h("ul", { class: "org-plan" }, ...p.plan.map((t) => h("li", {}, t)))),
            h(
                "section",
                { class: "org-card muted org-hint" },
                "This page is the place for it: add the tool to ",
                h("code", {}, "web/js/tools.js"),
                " and ",
                h("code", {}, "src/overture/ops/"),
                ". Songs, scope, preview and staging come with the page.",
            ),
        );
    }

    function drawActions() {
        const stage = h("button", { class: "primary", disabled: !ids.length || busy }, ids.length ? `Stage for ${plural(ids.length, "song")}` : "Stage");
        stage.addEventListener("click", stageNow);
        actions.replaceChildren(stage, h("span", { class: "muted" }, "Nothing is written yet: review the changes under Changes → Staged, then apply (undo stays available)."));
        actions.hidden = !session.canWrite;
    }

    async function stageNow() {
        if (!form || !ids.length) return;
        busy = true;
        error.textContent = "";
        drawActions();
        try {
            const out = await api(`/ops/${current}`, { method: "POST", body: { ids, params: form.params() } });
            toast(`Staged ${plural(out.patches, "song")}${out.skipped ? `, ${out.skipped} skipped` : ""}. Review it under Changes → Staged.`);
            location.hash = `#/staged?id=${out.changeset.id}`;
        } catch (err) {
            error.textContent = err.message;
            busy = false;
            drawActions();
        }
    }

    function schedulePreview() {
        if (!form) return;
        clearTimeout(previewTimer);
        fill(previewBox, h("div", { class: "org-card-head" }, h("h3", {}, "Preview")), h("div", { class: "muted" }, ids.length ? "Working out the changes…" : "Choose the songs first."));
        drawActions();
        if (!ids.length) return;
        previewTimer = setTimeout(runPreview, 350);
    }

    async function runPreview() {
        const mine = ++previewRun;
        let params;
        try {
            params = form.params();
        } catch (err) {
            return renderPreview(mine, { error: err.message });
        }
        try {
            const out = await api(`/ops/${current}/preview`, { method: "POST", body: { ids, params } });
            renderPreview(mine, { out });
        } catch (err) {
            renderPreview(mine, { error: err.message });
        }
    }

    function change(c) {
        return h(
            "div",
            { class: "org-change" },
            h("span", { class: "diff-field" }, `${c.field === "id3_version" ? "ID3 version" : c.field}: `),
            h("span", { class: "old" }, describeValue(c.old)),
            " → ",
            h("span", { class: "new" }, describeValue(c.new)),
        );
    }

    function renderPreview(mine, { out, error: message }) {
        if (mine !== previewRun) return;
        const head = (text) => h("div", { class: "org-card-head" }, h("h3", {}, "Preview"), text ? h("span", { class: "org-count" }, text) : null);
        if (message) return fill(previewBox, head(""), h("div", { class: "err" }, message));
        if (!out.patches) {
            return fill(
                previewBox,
                head("no change"),
                h("div", { class: "muted" }, `This would not change anything${out.skipped ? ` (${plural(out.skipped, "song")} skipped)` : ""}. Adjust the settings or choose other songs.`),
                ...out.skipped_examples.map((s) => h("div", { class: "muted org-skip" }, `${baseName(s.path)}: ${s.reason}`)),
            );
        }
        fill(
            previewBox,
            head(`${plural(out.patches, "song")} would change${out.skipped ? `, ${out.skipped} skipped` : ""}`),
            h(
                "div",
                { class: "org-examples" },
                ...out.examples.map((e) =>
                    h(
                        "div",
                        { class: "org-example" },
                        h("div", { class: "org-file", title: e.path }, baseName(e.path), h("span", { class: "muted" }, `  ${relativePath(e.path.slice(0, e.path.lastIndexOf("/")))}`)),
                        ...e.changes.map(change),
                        e.rename_to ? h("div", { class: "org-change" }, h("span", { class: "diff-field" }, "file: "), h("span", { class: "new" }, relativePath(e.rename_to) || e.rename_to)) : null,
                    ),
                ),
                out.more ? h("div", { class: "muted org-more" }, `…and ${plural(out.more, "more song")}`) : null,
            ),
        );
    }

    function choose(id) {
        current = id;
        drawRail();
        error.textContent = "";
        busy = false;
        drawTool();
        if (!PLANNED.some((p) => p.id === id)) {
            drawScope();
            resolveScope();
        }
    }

    const off = selection.on(() => {
        if (scope.kind === "selection" && form) resolveScope();
        else if (form) drawScope();
    });

    el.replaceChildren(h("div", { class: "filterbar" }, h("strong", {}, "Organize")), h("div", { class: "org-body" }, rail, h("div", { class: "org-scroll" }, work)));
    loadRoots().then(() =>
        api("/folders")
            .then((body) => {
                folders = body.folders.filter((f) => f.tracks > 0).sort((a, b) => a.path.localeCompare(b.path));
            })
            .catch(() => {})
            .finally(() => choose(current)),
    );
    drawRail();
    return {
        el,
        reload: () => resolveScope(),
        destroy: () => {
            off();
            clearTimeout(previewTimer);
        },
    };
}
