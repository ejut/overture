import { api, qs, upload } from "./api.js";
import { h } from "./dom.js";
import { describe, finished } from "./jobs.js";
import { loadRoots, relativePath } from "./roots.js";
import { session } from "./session.js";
import { icon } from "./icons.js";
import { toolsSection } from "./tools.js";
import { attachValues, suggestsValues } from "./values.js";
import { FIELDS, commonValue, buildPatches, matchTarget, splitMiddle } from "./logic.js";
import { openMatch } from "./match.js";

const FOLD_KEY = "overture.editorCollapsed";
const readFolded = () => {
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
    let activeTab = "metadata";
    let folded = readFolded();
    let edits = {};
    let lastKey = "";

    // Every state of the panel gets the fold arrow on top; folded, only the arrow (and a count) remains.
    function show(...kids) {
        const toggle = h(
            "button",
            {
                class: "aside-toggle",
                title: folded ? "Show the edit panel" : "Hide the edit panel",
                "aria-label": folded ? "Show the edit panel" : "Hide the edit panel",
                "aria-expanded": String(!folded),
                onclick: () => {
                    folded = !folded;
                    saveFolded(folded);
                    render();
                },
            },
            folded ? "«" : "»",
            folded && selection.size ? h("span", { class: "aside-count" }, String(selection.size)) : null,
        );
        el.classList.toggle("collapsed", folded);
        el.replaceChildren(toggle, h("div", { class: "aside-body" }, ...kids));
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
            const edit = edits.cover;
            let src = null;
            if (edit?.sha) {
                src = `/api/artwork/${edit.sha}?size=128`;
            } else if (edit?.clear || mixed) {
                // removed, or no single image to show: the empty cover stands in
            } else if (covered) {
                src = `/api/tracks/${covered.id}/art?size=128`;
            }
            // A cover can be looked up once the album is tied to a MusicBrainz release.
            const ids = new Set(tracks.map((t) => t.tags.musicbrainz_albumid || ""));
            const release = ids.size === 1 && [...ids][0] ? { id: [...ids][0] } : { reason: "Match this album on MusicBrainz first: the cover is found through its release id." };
            const findOnline = async () => {
                errorBox.textContent = "";
                try {
                    const found = await api(`/enrich/cover${qs({ release_id: release.id })}`, { method: "POST" });
                    // a found cover is written at once; other edits still pending in the panel are left alone
                    await submit(tracks, errorBox, true, null, null, { cover: { sha: found.sha } });
                } catch (err) {
                    errorBox.textContent = err.message;
                }
            };
            const file = h("input", {
                type: "file",
                accept: "image/jpeg,image/png",
                style: "display:none",
            });
            const take = async (image) => {
                try {
                    // Big PNGs bloat every file they are embedded in: fit within 1000 px and store as JPEG.
                    edits.cover = { sha: (await upload("/artwork?max_px=1000&jpeg=true", image)).sha };
                    render();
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
                        title: release.id ? "Search for this release's front cover on the Cover Art Archive" : release.reason,
                        disabled: !release.id || undefined,
                        onclick: findOnline,
                    },
                    icon("search"),
                    "Search",
                ),
                h("button", { title: "Paste an image from the clipboard", onclick: paste }, icon("clipboard"), "Paste"),
                h(
                    "button",
                    {
                        class: "danger",
                        title: "Remove the cover",
                        onclick: () => {
                            edits.cover = { clear: true };
                            render();
                        },
                    },
                    icon("trash"),
                    "Delete",
                ),
                edit
                    ? h(
                          "button",
                          {
                              title: "Undo the cover change",
                              onclick: () => {
                                  delete edits.cover;
                                  render();
                              },
                          },
                          icon("reset"),
                          "Undo",
                      )
                    : null,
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
                title: field.list ? "Separate values with ;" : "",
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
            const clearBtn = h(
                "button",
                {
                    title: "Remove this tag",
                    onclick: () => {
                        edits[field.key] = { clear: true };
                        input.value = "";
                        mark();
                        refreshStage();
                    },
                },
                "×",
            );
            mark();
            const row = h("div", { class: "field" }, h("label", { title: field.label }, field.label), input, clearBtn);
            if (suggestsValues(field)) attachValues(input, field);
            return row;
        });

        const tab = (id, label) =>
            h(
                "button",
                {
                    role: "tab",
                    "aria-selected": String(activeTab === id),
                    class: activeTab === id ? "on" : "",
                    onclick: () => {
                        activeTab = id;
                        render();
                    },
                },
                label,
            );
        show(
            ...[
                h("h3", {}, tracks.length === 1 ? "1 track" : `${tracks.length} tracks`),
                h("div", { class: "segmented editor-tabs", role: "tablist" }, tab("metadata", "Metadata"), tab("tools", "Batch tools")),
                ...(activeTab === "tools"
                    ? [toolsSection(tracks, { toast })]
                    : [pathLine(tracks.length === 1 ? tracks[0].path : sharedFolder(tracks)), coverBlock(), ...rows, matchButton(tracks), h("div", { class: "row sticky" }, apply, stage), errorBox]),
            ].filter(Boolean),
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
                toast(`Applied ${r.done} file${r.done === 1 ? "" : "s"}. Undo is under Changes → Applied (#${cs.id}).`);
                spent();
            }
            await onApplied?.(tracks.map((t) => t.id));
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
