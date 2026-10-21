import { api } from "./api.js";
import { h } from "./dom.js";

const TEXT_FIELDS = [
    ["title", "Title"],
    ["artists", "Artists"],
    ["album", "Album"],
    ["album_artists", "Album artist"],
    ["genres", "Genres"],
    ["date", "Date"],
];
const CASE_FIELDS = TEXT_FIELDS.filter(([k]) => k !== "date");

const checkbox = (label, checked = false) => {
    const input = h("input", { type: "checkbox", class: "switch", checked });
    return { input, el: h("label", { class: "tool-switch" }, h("span", {}, label), input) };
};
// A field toggle shown as a pill that fills with the accent colour when on.
const chip = (label, checked = false) => {
    const input = h("input", { type: "checkbox", checked });
    return { input, el: h("label", { class: "tool-chip" }, input, h("span", {}, label)) };
};
const labelled = (text, control) => h("label", { class: "tool-field" }, h("span", { class: "tool-label" }, text), control);
const note = (text) => h("div", { class: "tool-note" }, text);
const select = (options, value) => h("select", {}, ...options.map(([v, l]) => h("option", { value: v, selected: v === value }, l)));

/** Each operation: a title, a form, and a function turning the form into API params. */
const OPERATIONS = {
    find_replace: {
        title: "Find and replace",
        form() {
            const field = select(TEXT_FIELDS, "title");
            const find = h("input", { placeholder: "Find", spellcheck: "false" });
            const replace = h("input", {
                placeholder: "Replace with",
                spellcheck: "false",
            });
            const regex = checkbox("Regular expression (\\1 for groups)");
            const cs = checkbox("Match case");
            const whole = checkbox("Whole value only");
            return {
                els: [labelled("Field", field), labelled("Find", find), labelled("Replace with", replace), regex.el, cs.el, whole.el],
                params: () => ({
                    field: field.value,
                    find: find.value,
                    replace: replace.value,
                    regex: regex.input.checked,
                    case_sensitive: cs.input.checked,
                    whole_value: whole.input.checked,
                }),
            };
        },
    },
    renumber: {
        title: "Renumber tracks",
        form() {
            const order = select(
                [
                    ["path", "By file name"],
                    ["title", "By title"],
                    ["current", "Keep current order"],
                ],
                "path",
            );
            const start = h("input", { type: "number", min: "0", value: "1" });
            const total = checkbox("Also set the track total", true);
            return {
                els: [note("Numbers each album (and disc) of the selection 1…n."), labelled("Order", order), labelled("Start at", start), total.el],
                params: () => ({
                    order: order.value,
                    start: Number(start.value || 1),
                    set_total: total.input.checked,
                }),
            };
        },
    },
    from_filename: {
        title: "Tags from file names",
        form() {
            const pattern = h("input", {
                value: "{track} - {title}",
                spellcheck: "false",
            });
            const folder = checkbox("Match 'folder/filename'");
            return {
                els: [labelled("Pattern", pattern), note("Placeholders: {track} {disc} {title} {artist} {album} {album_artist} {year} {genre} {skip}"), folder.el],
                params: () => ({
                    pattern: pattern.value,
                    use_folder: folder.input.checked,
                }),
            };
        },
    },
    rename_from_tags: {
        title: "Rename files from tags",
        form() {
            const template = h("input", {
                value: "{track:02} - {title}",
                spellcheck: "false",
            });
            const move = checkbox("Also move into folders (under the library root)");
            const layout = select(
                [
                    ["{albumartist|artist|Unknown Artist}/{album|Unknown Album}", "Artist / Album"],
                    ["{albumartist|artist|Unknown Artist}/{album|Unknown Album} ({year})", "Artist / Album (Year)"],
                    ["{albumartist|artist|Unknown Artist}/{year} - {album|Unknown Album}", "Artist / Year - Album"],
                    ["{albumartist|artist|Unknown Artist}", "Artist only"],
                    ["{album|Unknown Album}", "Album only"],
                    ["", "Custom…"],
                ],
                "{albumartist|artist|Unknown Artist}/{album|Unknown Album}",
            );
            const folder = h("input", { value: layout.value, spellcheck: "false", title: "Folders under the library root, separated by /" });
            layout.addEventListener("change", () => {
                if (layout.value) folder.value = layout.value;
                else folder.focus();
            });
            folder.addEventListener("input", () => {
                layout.value = [...layout.options].some((o) => o.value === folder.value) ? folder.value : "";
            });
            const folders = h("div", { class: "move-options" }, note("Folders (same placeholders; “/” starts a subfolder):"), layout, folder);
            folders.hidden = true;
            move.input.addEventListener("change", () => (folders.hidden = !move.input.checked));
            const companions = checkbox("Take cover.jpg, .cue… along when a whole folder moves", true);
            return {
                els: [
                    labelled("File name", template),
                    note(
                        "Fields: {title} {artist} {artists} {album} {albumartist} {year} {date} {genre} {track} {disc} {tracktotal} {disctotal}. {track:02} pads to 2 digits; {a|b|text} takes the first one that is set. The extension is kept.",
                    ),
                    move.el,
                    folders,
                    companions.el,
                    note("Existing files are never overwritten. Navidrome may treat renamed files as new tracks (play counts, ratings and playlists can be lost)."),
                ],
                params: () => ({
                    template: template.value,
                    move: move.input.checked,
                    folder: move.input.checked ? folder.value : "",
                    companions: companions.input.checked,
                }),
            };
        },
    },
    change_case: {
        title: "Change case",
        form() {
            const boxes = CASE_FIELDS.map(([k, l]) => ({
                k,
                ...chip(l, k === "title"),
            }));
            const style = select(
                [
                    ["title", "Title Case"],
                    ["sentence", "Sentence case"],
                    ["lower", "lower case"],
                    ["upper", "UPPER CASE"],
                ],
                "title",
            );
            return {
                els: [labelled("Fields", h("div", { class: "tool-chips" }, ...boxes.map((b) => b.el))), labelled("Style", style)],
                params: () => ({
                    fields: boxes.filter((b) => b.input.checked).map((b) => b.k),
                    style: style.value,
                }),
            };
        },
    },
};

/** Batch tools for the selected tracks: each stages a changeset (nothing is written yet). */
export function toolsSection(tracks, { toast }) {
    const picker = select([["", "Choose a tool…"], ...Object.entries(OPERATIONS).map(([k, o]) => [k, o.title])], "");
    const body = h("div", { class: "tool-body" });
    const error = h("div", { class: "err" });
    let current = null;

    picker.addEventListener("change", () => {
        error.textContent = "";
        current = null;
        body.replaceChildren();
        const op = OPERATIONS[picker.value];
        if (!op) return;
        const form = op.form();
        const run = h("button", { class: "primary" }, `Stage for ${tracks.length} track${tracks.length === 1 ? "" : "s"}`);
        run.addEventListener("click", async () => {
            error.textContent = "";
            run.disabled = true;
            try {
                const out = await api(`/ops/${picker.value}`, {
                    method: "POST",
                    body: { ids: tracks.map((t) => t.id), params: form.params() },
                });
                toast(`Staged ${out.patches} tracks${out.skipped ? `, ${out.skipped} skipped` : ""}`);
                location.hash = `#/staged?id=${out.changeset.id}`;
            } catch (err) {
                error.textContent = err.message;
            } finally {
                run.disabled = false;
            }
        });
        current = form;
        body.replaceChildren(...form.els, h("div", { class: "row" }, run));
    });

    return h(
        "details",
        { class: "tools" },
        h("summary", {}, h("span", {}, "Batch tools"), h("span", { class: "tool-sub" }, "Stage edits for the selection")),
        h("div", { class: "tool-card" }, picker, body, error),
    );
}
