import { api, qs, upload } from "./api.js";
import { h } from "./dom.js";
import { describe, finished } from "./jobs.js";
import { loadRoots, relativePath } from "./roots.js";
import { session } from "./session.js";
import { icon } from "./icons.js";
import { clearButton } from "./clear.js";
import { attachValues, suggestsValues } from "./values.js";
import { FIELDS, commonValue, buildPatches, matchTarget, splitMiddle } from "./logic.js";
import { openCoverPicker } from "./coverpicker.js";
import { openMatch } from "./match.js";
import { infoBody } from "./editorinfo.js";

const FOLD_KEY = "overture.editorCollapsed";
export const readFolded = () => {
    try {
        return localStorage.getItem(FOLD_KEY) === "1";
    } catch {
        return false;
    }
};
const saveFolded = (on) => {
    try {
        localStorage.setItem(FOLD_KEY, on ? "1" : "0");
    } catch {
        /* storage unavailable: the panel just opens expanded next time */
    }
};

/**
 * Side panel: edit the selected tracks and stage the result as a changeset, or (with "Apply
 * immediately") write it to the files at once and stay on the page: `onApplied(ids)` then
 * refreshes the rows that were edited.
 */
export function editorPanel(selection, { onStaged, onApplied, toast }) {
    const el = h("aside");
    // a handle on the panel's left edge: drag to widen or narrow it (remembered, like the folder tree's)
    const WIDTH_KEY = "overture.editorWidth";
    const clamp = (w) => Math.max(260, Math.min(720, Math.round(w)));
    try {
        const saved = Number(localStorage.getItem(WIDTH_KEY));
        if (saved) el.style.setProperty("--aside-w", `${clamp(saved)}px`);
    } catch {
        /* the default width */
    }
    const grip = h("div", { class: "aside-grip", role: "separator", "aria-orientation": "vertical", title: "Drag to resize" });
    grip.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        grip.setPointerCapture(e.pointerId);
        const startX = e.clientX;
        const startW = el.getBoundingClientRect().width;
        el.classList.add("resizing");
        const move = (ev) => el.style.setProperty("--aside-w", `${clamp(startW - (ev.clientX - startX))}px`);
        const up = () => {
            grip.removeEventListener("pointermove", move);
            grip.removeEventListener("pointerup", up);
            el.classList.remove("resizing");
            try {
                localStorage.setItem(WIDTH_KEY, String(clamp(el.getBoundingClientRect().width)));
            } catch {
                /* the width just does not stick */
            }
        };
        grip.addEventListener("pointermove", move);
        grip.addEventListener("pointerup", up);
    });
    // which sections are folded away: remembered in this browser
    const SECTIONS_KEY = "overture.editorSections";
    let shut = new Set();
    try {
        shut = new Set(JSON.parse(localStorage.getItem(SECTIONS_KEY) ?? "[]"));
    } catch {
        /* all sections open */
    }
    const section = (id, title, ...kids) => {
        const body = h("div", { class: "sec-body", hidden: shut.has(id) }, ...kids);
        const head = h(
            "button",
            {
                type: "button",
                class: `sec-head${shut.has(id) ? "" : " open"}`,
                "aria-expanded": String(!shut.has(id)),
                onclick: () => {
                    const open = body.hidden;
                    body.hidden = !open;
                    head.classList.toggle("open", open);
                    head.setAttribute("aria-expanded", String(open));
                    open ? shut.delete(id) : shut.add(id);
                    try {
                        localStorage.setItem(SECTIONS_KEY, JSON.stringify([...shut]));
                    } catch {
                        /* the fold just does not stick */
                    }
                },
            },
            icon("chevron"),
            title,
        );
        return h("section", { class: "sec" }, head, body);
    };
    const GROUPS = {
        metadata: ["title", "artists", "album", "album_artists", "genres", "track_number", "date"],
        extended: ["composers", "comment", "compilation", "track_total", "disc_number", "disc_total"],
        musicbrainz: ["musicbrainz_recordingid", "musicbrainz_albumid"],
    };
    let lastCover = null; // the last cover change made here: {id: changeset, ids: its tracks}
    let folded = readFolded();
    let edits = {};
    let lastKey = "";

    /** Fold or unfold the panel; the filter bars' buttons follow through `overture:editor-state`. */
    function setFolded(on) {
        folded = on;
        saveFolded(folded);
        render();
        window.dispatchEvent(new CustomEvent("overture:editor-state", { detail: { folded } }));
    }
    window.addEventListener("overture:toggle-editor", () => setFolded(!folded));

    // The panel is hidden and shown with the button in the list's bar; hidden, it is gone entirely.
    function show(...kids) {
        el.classList.toggle("collapsed", folded);
        // folded, the body is only faded out and clipped, so the panel can slide
        el.replaceChildren(grip, h("div", { class: "aside-inner" }, h("div", { class: "aside-body" }, ...kids)));
    }

    function render() {
        const tracks = selection.tracks;
        const key = tracks.map((t) => t.id).join(",");
        if (key !== lastKey) edits = {};
        lastKey = key;

        if (!session.canWrite) {
            show(h("div", { class: "muted" }, "Read-only account: ask an administrator for edit access."));
            return;
        }
        if (!tracks.length) {
            show(h("div", { class: "muted" }, "Select tracks to edit them. Shift-click selects a range, Ctrl/⌘-click adds."));
            return;
        }

        const errorBox = h("div", { class: "err" });
        const stage = h("button", { title: "Review the changes under Changes → Staged before writing them", onclick: () => submit(tracks, errorBox, false, stage, apply) }, "Stage");
        const apply = h(
            "button",
            { class: "primary", title: "Write the changes to the files now; Undo stays available under Changes → Applied", onclick: () => submit(tracks, errorBox, true, apply, stage) },
            "Apply",
        );
        const refreshStage = () => {
            const n = Object.keys(edits).length;
            stage.disabled = apply.disabled = n === 0;
            const what = n ? `${n} field${n > 1 ? "s" : ""} for ${tracks.length} track${tracks.length > 1 ? "s" : ""}` : "";
            if (what) {
                stage.title = `Stage ${what} for review`;
                apply.title = `Write ${what} to the files now`;
            }
        };

        // One line, shortened in the middle like Finder ("Adele/21/05 Set Fi…ain.mp3"); the full path is the tooltip.
        // Several tracks: their common folder, or a note; the line is always there so the panel does not shift.
        const sharedFolder = (tracks) => {
            const folders = new Set(tracks.map((t) => t.folder));
            return folders.size === 1 ? [...folders][0] : null;
        };
        const pathLine = (path) => {
            if (!path) return h("div", { class: "path mid muted" }, "In several folders");
            const [head, tail] = splitMiddle(relativePath(path), 24);
            return h("div", { class: "path mid", title: path }, h("span", { class: "mid-head" }, head), tail ? h("span", { class: "mid-tail" }, tail) : null);
        };

        const matchButton = (tracks) => {
            const target = matchTarget(tracks);
            return h(
                "div",
                { class: "row" },
                h(
                    "button",
                    {
                        disabled: !target.key,
                        title: target.key ? "Find this album on MusicBrainz and take its tags" : target.reason,
                        onclick: () => openMatch(target.key, { toast }),
                    },
                    "Match on MusicBrainz…",
                ),
            );
        };

        const coverBlock = () => {
            const covered = tracks.find((t) => t.tags.cover);
            const mixed = new Set(tracks.map((t) => t.tags.cover ?? null)).size > 1;
            let src = null;
            if (!mixed && covered) src = `/api/tracks/${covered.id}/art?size=256`; // mixed covers: the empty cover stands in
            // A cover can be looked up once the album is tied to a MusicBrainz release.
            const ids = new Set(tracks.map((t) => t.tags.musicbrainz_albumid || ""));
            const release = ids.size === 1 && [...ids][0] ? { id: [...ids][0] } : { reason: "Match this album on MusicBrainz first: the cover is found through its release id." };
            // Every cover change is written at once; other edits still pending in the panel are left alone.
            const applyCover = async (cover) => {
                const id = await submit(tracks, errorBox, true, null, null, { cover });
                if (id) {
                    lastCover = { id, ids: tracks.map((t) => t.id).join() };
                    render();
                }
            };
            const undoable = lastCover?.ids === tracks.map((t) => t.id).join();
            const undoCover = async () => {
                errorBox.textContent = "";
                try {
                    await finished(await api(`/changesets/${lastCover.id}/undo`, { method: "POST" }));
                    lastCover = null;
                    toast("Cover change undone");
                    await onApplied?.(tracks.map((t) => t.id));
                } catch (err) {
                    errorBox.textContent = err.message;
                }
                render();
            };
            const findOnline = async () => {
                errorBox.textContent = "";
                const same = (field) =>
                    commonValue(
                        tracks,
                        FIELDS.find((f) => f.key === field),
                    ).value;
                const sha = await openCoverPicker({ artist: same("album_artists") || same("artists"), album: same("album"), releaseId: release.id });
                if (sha) await applyCover({ sha });
            };
            const file = h("input", {
                type: "file",
                accept: "image/jpeg,image/png",
                style: "display:none",
            });
            const take = async (image) => {
                try {
                    // Big PNGs bloat every file they are embedded in: fit within 1000 px and store as JPEG.
                    await applyCover({ sha: (await upload("/artwork?max_px=1000&jpeg=true", image)).sha });
                } catch (err) {
                    errorBox.textContent = err.message;
                }
            };
            file.addEventListener("change", () => file.files[0] && take(file.files[0]));
            const paste = async () => {
                errorBox.textContent = "";
                try {
                    for (const item of await navigator.clipboard.read()) {
                        const type = item.types.find((t) => t === "image/png" || t === "image/jpeg");
                        if (type) return take(await item.getType(type));
                    }
                    errorBox.textContent = "There is no PNG or JPEG image on the clipboard.";
                } catch {
                    errorBox.textContent = "The browser did not let Overture read the clipboard. Allow clipboard access (it needs https or localhost) and try again.";
                }
            };
            const buttons = h(
                "div",
                { class: "row cover-buttons" },
                h("button", { title: "Upload an image", onclick: () => file.click() }, icon("upload"), "Upload"),
                h(
                    "button",
                    {
                        title: "Search the cover art sources for this album",
                        disabled:
                            !commonValue(
                                tracks,
                                FIELDS.find((f) => f.key === "album"),
                            ).value || undefined,
                        onclick: findOnline,
                    },
                    icon("search"),
                    "Search",
                ),
                h("button", { title: "Paste an image from the clipboard", onclick: paste }, icon("clipboard"), "Paste"),
                h("button", { title: "Undo the last cover change", disabled: !undoable || undefined, onclick: undoCover }, icon("reset"), "Undo"),
                h("button", { class: "danger", title: "Remove the cover", onclick: () => applyCover({ clear: true }) }, icon("trash"), "Delete"),
            );
            return h(
                "div",
                { class: "cover" },
                h("div", { class: "cover-art" }, src ? h("img", { src, class: "cover-img", alt: "cover" }) : h("div", { class: "cover-img none" }, "♪"), file),
                buttons,
            );
        };

        const rows = FIELDS.map((field) => {
            const { same, value } = commonValue(tracks, field);
            const input = h("input", {
                value: edits[field.key]?.text ?? value,
                placeholder: same ? "" : "‹mixed›",
                title: field.hint ?? (field.list ? "Separate values with ;" : ""),
            });
            const mark = () => {
                const e = edits[field.key];
                input.classList.toggle("dirty", !!e && !e.clear);
                input.classList.toggle("cleared", !!e?.clear);
            };
            input.addEventListener("input", () => {
                if (input.value === value) delete edits[field.key];
                else edits[field.key] = { text: input.value };
                mark();
                refreshStage();
            });
            const clearBtn = clearButton(() => {
                edits[field.key] = { clear: true };
                input.value = "";
                mark();
                refreshStage();
            }, "Remove this tag");
            // the return arrow: put the field back to what the file has
            const undoBtn = h("button", { type: "button", class: "undo-x", title: "Undo this edit", "aria-label": "Undo this edit", tabindex: "-1" }, icon("reset"));
            undoBtn.addEventListener("click", () => {
                delete edits[field.key];
                input.value = value;
                mark();
                refreshStage();
            });
            mark();
            const row = h("div", { class: "field" }, h("label", { title: field.label }, field.label), input, clearBtn, undoBtn);
            if (suggestsValues(field)) attachValues(input, field);
            // Enter writes the pending edits (unless a suggestion list just took the key)
            input.addEventListener("keydown", (e) => {
                if (e.key !== "Enter" || e.defaultPrevented || e.isComposing || apply.disabled) return;
                e.preventDefault();
                apply.click();
            });
            return [field.key, row];
        });
        const group = (id) => rows.filter(([key]) => GROUPS[id].includes(key)).map(([, row]) => row);

        show(
            h("h3", {}, tracks.length === 1 ? "1 track" : `${tracks.length} tracks`),
            pathLine(tracks.length === 1 ? tracks[0].path : sharedFolder(tracks)),
            section("cover", "Cover", coverBlock()),
            section("metadata", "Metadata", ...group("metadata")),
            section("extended", "Extended metadata", ...group("extended")),
            section("musicbrainz", "MusicBrainz", ...group("musicbrainz"), matchButton(tracks)),
            section("info", "Info", infoBody(tracks)),
            h("div", { class: "row sticky" }, apply, stage),
            errorBox,
        );
        refreshStage();
    }

    async function submit(tracks, errorBox, immediately, button, other, only = null) {
        const used = only ?? edits;
        errorBox.textContent = "";
        const label = tracks.length === 1 ? `Edit ${tracks[0].title || tracks[0].path.split("/").pop()}` : `Edit ${tracks.length} tracks`;
        let cs;
        try {
            cs = await api("/changesets", {
                method: "POST",
                body: { label: only?.cover ? `Cover for ${tracks.length === 1 ? "1 track" : `${tracks.length} tracks`}` : label, patches: buildPatches(tracks, used) },
            });
        } catch (err) {
            errorBox.textContent = err.message;
            toast("Could not stage changes", true);
            return;
        }
        const spent = () => (only ? Object.keys(only).forEach((k) => delete edits[k]) : (edits = {}));
        if (!immediately) {
            spent();
            onStaged(cs);
            return;
        }
        if (button) {
            button.disabled = other.disabled = true;
            button.textContent = "Applying…";
        }
        try {
            const job = await finished(await api(`/changesets/${cs.id}/apply`, { method: "POST" }));
            const r = job.result ?? {};
            if (job.status !== "succeeded" || r.conflicts || r.failed) {
                // what could not be written stays visible under Changes
                errorBox.textContent = `${describe(job)}. See Changes → Applied, changeset #${cs.id}.`;
                toast(`Changeset #${cs.id} was not fully applied`, true);
            } else {
                spent(); // the refreshed rows are the feedback: no toast
            }
            await onApplied?.(tracks.map((t) => t.id));
            return r.done ? cs.id : null;
        } catch (err) {
            errorBox.textContent = `${err.message}. The changes are staged as #${cs.id}.`;
        } finally {
            window.dispatchEvent(new Event("overture:badges"));
            render();
        }
    }

    selection.on(render);
    render();
    loadRoots().then(render); // paths are shown without their library folder once the folders are known
    return { el, rerender: render };
}
