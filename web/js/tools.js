import { api } from "./api.js";
import { h } from "./dom.js";
import { dateLabel } from "./prefs.js";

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
const dateField = () => TEXT_FIELDS.map(([k, l]) => [k, k === "date" ? dateLabel() : l]);
const select = (options, value) => h("select", {}, ...options.map(([v, l]) => h("option", { value: v, selected: v === value }, l)));

/** Each operation: a title, a form, and a function turning the form into API params. Used by the Organize page. */
export const OPERATIONS = {
    find_replace: {
        group: "Tags",
        blurb: "Replace text in one tag across many songs, with plain text or a regular expression.",
        title: "Find and replace",
        form() {
            const field = select(dateField(), "title");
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
        group: "Tags",
        blurb: "Number the songs of each album and disc 1…n, and set the track total.",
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
        group: "Tags",
        blurb: "Read tags out of file names (and folder names) with a pattern like {track} - {title}.",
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
        group: "Files",
        blurb: "Rename files from their tags, and optionally move them into Artist / Album folders.",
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
    id3_convert: {
        group: "Files",
        blurb: "Convert the ID3 tags of MP3 files between version 2.3 and 2.4.",
        title: "Convert ID3 version",
        form() {
            const version = select(
                [
                    ["2.3", "ID3v2.3"],
                    ["2.4", "ID3v2.4"],
                ],
                "2.3",
            );
            // splitting at "/" only makes sense for 2.4, which can hold several values
            const split = checkbox("Also split several artists or genres written as “A/B” into separate values");
            const boxes = [
                ["artists", "Artists", true],
                ["album_artists", "Album artist", true],
                ["genres", "Genres", false],
                ["composers", "Composers", false],
            ].map(([k, l, on]) => ({ k, ...chip(l, on) }));
            const keep = h("input", { value: "AC/DC", spellcheck: "false", placeholder: "AC/DC, …" });
            const splitting = h(
                "div",
                { class: "move-options" },
                labelled("Fields", h("div", { class: "tool-chips" }, ...boxes.map((b) => b.el))),
                labelled("Keep whole", keep),
                note("Names that contain a “/” themselves, separated by commas. The preview shows every value that would be cut."),
            );
            const sync = () => (splitting.hidden = version.value !== "2.4" || !split.input.checked);
            const syncSplit = () => {
                split.el.hidden = version.value !== "2.4";
                sync();
            };
            version.addEventListener("change", syncSplit);
            split.input.addEventListener("change", sync);
            syncSplit();
            return {
                els: [
                    labelled("Convert to", version),
                    note(
                        "Only MP3 tags in the other version are rewritten; other files are skipped. 2.3 works in almost every player: it keeps the year (and day and month when the file has them) and joins several artists or genres with “/”. 2.4 allows a full date and several values per field.",
                    ),
                    split.el,
                    splitting,
                    note("Undo returns the tag to its old version and values."),
                ],
                params: () => ({
                    version: version.value,
                    split: version.value === "2.4" && split.input.checked ? boxes.filter((b) => b.input.checked).map((b) => b.k) : [],
                    keep: keep.value
                        .split(",")
                        .map((x) => x.trim())
                        .filter(Boolean),
                }),
            };
        },
    },
    change_case: {
        group: "Tags",
        blurb: "Title Case, Sentence case, lower or UPPER for the tags you choose.",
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
