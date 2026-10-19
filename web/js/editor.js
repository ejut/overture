import { api, upload } from "./api.js";
import { h } from "./dom.js";
import { session } from "./session.js";
import { toolsSection } from "./tools.js";
import { FIELDS, commonValue, buildPatches } from "./logic.js";

/** Side panel: edit the selected tracks and stage the result as a changeset. */
export function editorPanel(selection, { onStaged, toast }) {
    const el = h("aside");
    let edits = {};
    let lastKey = "";

    function render() {
        const tracks = selection.tracks;
        const key = tracks.map((t) => t.id).join(",");
        if (key !== lastKey) edits = {};
        lastKey = key;

        if (!session.canWrite) {
            el.replaceChildren(h("div", { class: "muted" }, "Read-only account: ask an administrator for edit access."));
            return;
        }
        if (!tracks.length) {
            el.replaceChildren(h("div", { class: "muted" }, "Select tracks to edit them. Shift-click selects a range, Ctrl/⌘-click adds."));
            return;
        }

        const errorBox = h("div", { class: "err" });
        const stage = h("button", { class: "primary", onclick: () => submit(tracks, errorBox) }, "Stage changes");
        const refreshStage = () => {
            const n = Object.keys(edits).length;
            stage.disabled = n === 0;
            stage.textContent = n ? `Stage ${n} field${n > 1 ? "s" : ""} for ${tracks.length}` : "Stage changes";
        };

        const coverBlock = () => {
            const covered = tracks.find((t) => t.tags.cover);
            const mixed = new Set(tracks.map((t) => t.tags.cover ?? null)).size > 1;
            const edit = edits.cover;
            let src = null;
            let caption = "No cover";
            if (edit?.sha) {
                src = `/api/artwork/${edit.sha}?size=128`;
                caption = "New cover (applied when you stage)";
            } else if (edit?.clear) {
                caption = "Cover will be removed";
            } else if (covered) {
                src = `/api/tracks/${covered.id}/art?size=128`;
                caption = mixed ? "Covers differ across the selection" : "";
            } else if (mixed) {
                caption = "Covers differ across the selection";
            }
            const shrink = h("input", { type: "checkbox", checked: true });
            const file = h("input", {
                type: "file",
                accept: "image/jpeg,image/png",
                style: "display:none",
            });
            file.addEventListener("change", async () => {
                if (!file.files[0]) return;
                try {
                    // Big PNGs bloat every file they are embedded in: shrink and convert unless asked not to.
                    const query = shrink.checked ? "?max_px=1000&jpeg=true" : "";
                    edits.cover = {
                        sha: (await upload(`/artwork${query}`, file.files[0])).sha,
                    };
                    render();
                } catch (err) {
                    errorBox.textContent = err.message;
                }
            });
            return h(
                "div",
                { class: "cover" },
                src ? h("img", { src, class: "cover-img", alt: "cover" }) : h("div", { class: "cover-img none" }, "♪"),
                h(
                    "div",
                    {},
                    h("div", { class: "muted" }, caption),
                    h(
                        "label",
                        {
                            class: "check muted",
                            title: "Fit within 1000 px and store as JPEG",
                        },
                        shrink,
                        " shrink to 1000 px JPEG",
                    ),
                    h(
                        "div",
                        { class: "row" },
                        h("button", { onclick: () => file.click() }, "Choose image…"),
                        h(
                            "button",
                            {
                                class: "danger",
                                onclick: () => {
                                    edits.cover = { clear: true };
                                    render();
                                },
                            },
                            "Remove",
                        ),
                        edit
                            ? h(
                                  "button",
                                  {
                                      onclick: () => {
                                          delete edits.cover;
                                          render();
                                      },
                                  },
                                  "Reset",
                              )
                            : null,
                    ),
                    file,
                ),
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
            return h("div", { class: "field" }, h("label", { title: field.label }, field.label), input, clearBtn);
        });

        el.replaceChildren(
            ...[
                h("h3", {}, tracks.length === 1 ? "1 track" : `${tracks.length} tracks`),
                tracks.length === 1 ? h("div", { class: "path" }, tracks[0].path) : null,
                coverBlock(),
                ...rows,
                h("div", { class: "row sticky" }, stage, h("button", { onclick: () => selection.clear() }, "Deselect")),
                errorBox,
                toolsSection(tracks, { toast }),
            ].filter(Boolean),
        );
        refreshStage();
    }

    async function submit(tracks, errorBox) {
        errorBox.textContent = "";
        const label = tracks.length === 1 ? `Edit ${tracks[0].title || tracks[0].path.split("/").pop()}` : `Edit ${tracks.length} tracks`;
        try {
            const cs = await api("/changesets", {
                method: "POST",
                body: { label, patches: buildPatches(tracks, edits) },
            });
            edits = {};
            onStaged(cs);
        } catch (err) {
            errorBox.textContent = err.message;
            toast("Could not stage changes", true);
        }
    }

    selection.on(render);
    render();
    return { el, rerender: render };
}
