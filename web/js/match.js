import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { describe, finished } from "./jobs.js";
import { FIELDS, describeValue } from "./logic.js";
import { openModal } from "./modal.js";
import { session } from "./session.js";

export const FIELD_LABELS = {
    ids: "MusicBrainz IDs",
    title: "Track titles",
    artists: "Track artists",
    album: "Album title",
    album_artists: "Album artist",
    date: "Release date",
    numbers: "Track / disc numbers and totals",
    cover: "Album art",
};

const CHOICES_KEY = "overture.matchFields";

/** What was ticked last time ("cover" among the field groups for the cover art box), or null. */
function savedChoices() {
    try {
        const saved = JSON.parse(localStorage.getItem(CHOICES_KEY));
        if (Array.isArray(saved)) return saved;
    } catch {
        /* no storage or unreadable: use the defaults */
    }
    return null;
}

const TAG_LABELS = Object.fromEntries(FIELDS.map((f) => [f.key, f.label]));

/**
 * Match an album to a MusicBrainz release in a dialog over the current page, in two steps:
 * 1. pick the release; 2. see its tracks against yours, choose what to take and what would change,
 * then Apply (writes at once) or Stage (for review). Nothing navigates away; when files changed,
 * `overture:changed` tells the page behind to reload.
 */
export function openMatch(albumKey, { toast }) {
    const modal = openModal({ title: "Match on MusicBrainz", wide: true });
    const el = modal.body;
    let status = null;
    let selected = null;
    const chosen = new Set();
    let coverSha = null; // the release's cover, once fetched and ticked
    let wantCover = false; // remembered: the cover art box is ticked whenever a release is chosen
    const remember = () => {
        try {
            localStorage.setItem(CHOICES_KEY, JSON.stringify([...chosen, ...(wantCover ? ["cover"] : [])]));
        } catch {
            /* the choices just do not stick */
        }
    };
    const covers = new Map(); // release id → fetched cover, so ticking twice does not download twice

    const say = (text, cls = "muted") => el.replaceChildren(h("div", { class: cls }, text));
    const footer = (...buttons) => modal.footer.replaceChildren(...buttons.flat().filter(Boolean));
    const closeButton = () => h("button", { onclick: () => modal.close() }, "Close");
    const steps = (n) =>
        h(
            "div",
            { class: "steps" },
            h("span", { class: n === 1 ? "on" : "" }, "1 · Choose the release"),
            h("span", { class: "muted" }, "›"),
            h("span", { class: n === 2 ? "on" : "" }, "2 · Review and apply"),
        );

    // ---- step 1: the release ------------------------------------------------

    const artistInput = h("input", { placeholder: "Artist", spellcheck: "false" });
    const albumInput = h("input", { placeholder: "Album", spellcheck: "false" });
    const yearInput = h("input", { placeholder: "Year", size: 4, maxlength: 4, style: "width:56px", title: "Releases from this year are listed first" });
    const searchBox = h("form", { class: "inline" }, h("strong", {}, "Search MusicBrainz for"), artistInput, albumInput, yearInput, h("button", { type: "submit" }, "Search"));
    const results = h("div");
    searchBox.addEventListener("submit", (e) => {
        e.preventDefault();
        search();
    });

    const next = h("button", { class: "primary", disabled: true, onclick: () => reviewStep() }, "Next");

    async function search() {
        selected = null;
        next.disabled = true;
        results.replaceChildren(h("div", { class: "muted" }, "Searching MusicBrainz…"));
        try {
            renderReleases(await api(`/enrich/candidates${qs({ album_key: albumKey, artist: artistInput.value, album: albumInput.value, year: yearInput.value })}`));
        } catch (err) {
            results.replaceChildren(h("div", { class: "err" }, err.message));
        }
    }

    function renderReleases(found) {
        if (!found.length)
            return results.replaceChildren(
                h("div", { class: "muted" }, "MusicBrainz has no release for that artist and album. Change the search above (try just the album title, or leave the artist empty)."),
            );
        const rows = found.map((c) => {
            const tr = h(
                "tr",
                { class: "clickable" },
                h("td", {}, h("input", { type: "radio", name: "release" })),
                h(
                    "td",
                    { class: "wrap" },
                    h("a", { href: `https://musicbrainz.org/release/${c.id}`, target: "_blank", rel: "noopener" }, c.title),
                    " ",
                    h("span", { class: "muted" }, c.artists.join(", ")),
                ),
                h("td", {}, c.date ?? ""),
                h("td", {}, c.country ?? ""),
                h("td", { class: "num" }, c.track_count),
                h(
                    "td",
                    {},
                    c.checked
                        ? h("span", { class: c.matched === c.total ? "s-applied" : c.matched ? "s-partial" : "s-conflict" }, `${c.matched}/${c.total} tracks`)
                        : h("span", { class: "muted" }, "not checked"),
                ),
            );
            tr.choose = () => {
                selected = c;
                rows.forEach((r) => r.classList.toggle("sel", r === tr));
                tr.querySelector("input").checked = true;
                next.disabled = false;
            };
            tr.addEventListener("click", (e) => e.target.tagName !== "A" && tr.choose());
            tr.addEventListener("dblclick", (e) => e.target.tagName !== "A" && reviewStep());
            return tr;
        });
        results.replaceChildren(
            h(
                "table",
                { class: "grid" },
                h(
                    "colgroup",
                    {},
                    h("col", { style: "width:28px" }),
                    h("col"),
                    h("col", { style: "width:90px" }),
                    h("col", { style: "width:50px" }),
                    h("col", { style: "width:56px" }),
                    h("col", { style: "width:110px" }),
                ),
                h("thead", {}, h("tr", {}, h("th", {}, ""), h("th", {}, "Release"), h("th", {}, "Date"), h("th", {}, "Ctry"), h("th", { class: "num" }, "Tracks"), h("th", {}, "Fit"))),
                h("tbody", {}, ...rows),
            ),
        );
        rows[0].choose(); // the candidates come best first: start with that one selected
    }

    async function releaseStep() {
        footer(h("span", { class: "spacer" }), next, closeButton());
        el.replaceChildren(steps(1), searchBox, results);
        if (!results.children.length) await search();
    }

    async function load() {
        say("Loading…");
        try {
            status = await api("/enrich/status");
            if (!status.configured) return say(status.message, "err");
            const saved = savedChoices();
            (saved ? saved.filter((f) => status.fields.includes(f)) : status.default_fields).forEach((f) => chosen.add(f));
            wantCover = !!saved?.includes("cover");
            const guess = await api(`/enrich/guess${qs({ album_key: albumKey })}`);
            artistInput.value = guess.artist;
            albumInput.value = guess.album;
            yearInput.value = guess.year;
            await releaseStep();
        } catch (err) {
            say(err.message, "err");
        }
    }

    // ---- step 2: tracks, what to take, what changes ----------------------------

    const apply = h("button", { class: "primary", disabled: true }, "Apply");
    const stage = h("button", { disabled: true }, "Stage");
    const hint = h("span", { class: "muted modal-hint" });
    let preview = null;
    let pending = false; // a new preview is being fetched: the old one stays on screen, dimmed
    let latest = 0;

    const value = (v) => h("span", {}, describeValue(v));

    function changeLines(t) {
        if (!t.changes.length) return h("span", { class: "muted" }, "no change");
        return h(
            "div",
            { class: "changes" },
            ...t.changes.map((c) =>
                c.field === "cover"
                    ? h(
                          "div",
                          {},
                          h("span", { class: "diff-field" }, "Cover: "),
                          h("span", { class: "old" }, c.old ? "current" : "none"),
                          " → ",
                          h("img", { class: "mini-cover", src: `/api/artwork/${c.new}?size=64`, alt: "new cover" }),
                      )
                    : h(
                          "div",
                          {},
                          h("span", { class: "diff-field" }, `${TAG_LABELS[c.field] ?? c.field}: `),
                          h("span", { class: "old" }, value(c.old)),
                          " → ",
                          h("span", { class: "new" }, value(c.new)),
                      ),
            ),
        );
    }

    function renderPreview() {
        const changed = preview ? preview.tracks.filter((t) => t.changes.length).length : 0;
        const something = chosen.size > 0 || !!coverSha;
        const ready = !!preview && !pending && changed > 0 && something && session.canWrite;
        table.classList.toggle("stale", pending || !something);
        apply.disabled = stage.disabled = !ready;
        hint.textContent = !something
            ? "Choose at least one thing to take."
            : pending
              ? "Updating…"
              : preview
                ? changed
                    ? `${changed} of ${preview.tracks.length} tracks change`
                    : "Nothing would change with these settings."
                : "";
        if (!preview) return table.replaceChildren(h("div", { class: "muted" }, "Working out the changes…"));
        const note = [];
        const unmatched = preview.tracks.filter((t) => !t.remote).length;
        if (unmatched) note.push(h("div", { class: "muted" }, `${unmatched} of your tracks match no track on the release: they only get the album-level tags.`));
        if (preview.unmatched_remote.length)
            note.push(
                h(
                    "div",
                    { class: "muted" },
                    `The release has ${preview.unmatched_remote.length} more track${preview.unmatched_remote.length > 1 ? "s" : ""} that you do not have: ${preview.unmatched_remote.map((r) => r.title).join(", ")}.`,
                ),
            );
        table.replaceChildren(
            h(
                "table",
                { class: "grid compare" },
                h("colgroup", {}, h("col", { style: "width:30%" }), h("col", { style: "width:30%" }), h("col")),
                h("thead", {}, h("tr", {}, h("th", {}, "Your track"), h("th", {}, "On the release"), h("th", {}, "What changes"))),
                h(
                    "tbody",
                    {},
                    ...preview.tracks.map((t) =>
                        h(
                            "tr",
                            {},
                            h("td", { class: "wrap" }, t.title || h("span", { class: "muted" }, t.path.split("/").pop())),
                            h(
                                "td",
                                { class: "wrap" },
                                t.remote ? `${t.remote.disc > 1 ? `${t.remote.disc}-` : ""}${t.remote.number}. ${t.remote.title}` : h("span", { class: "s-partial" }, "no match"),
                            ),
                            h("td", { class: "wrap" }, changeLines(t)),
                        ),
                    ),
                ),
            ),
            ...note,
        );
    }

    const table = h("div");

    async function refreshPreview() {
        const mine = ++latest;
        pending = chosen.size > 0 || !!coverSha;
        renderPreview();
        if (!pending) return;
        try {
            // "," stands for no field groups (an absent parameter would mean the defaults)
            const out = await api(`/enrich/preview${qs({ album_key: albumKey, release_id: selected.id, fields: [...chosen].join(",") || ",", cover_sha: coverSha })}`);
            if (mine !== latest) return;
            preview = out;
            pending = false;
            renderPreview();
        } catch (err) {
            if (mine === latest) {
                pending = false;
                preview = null;
                table.replaceChildren(h("div", { class: "err" }, err.message));
            }
        }
    }

    const submit = async (immediately) => {
        apply.disabled = stage.disabled = true;
        try {
            const out = await api("/enrich/stage", { method: "POST", body: { album_key: albumKey, release_id: selected.id, fields: [...chosen], cover_sha: coverSha } });
            const note = `${out.matched} matched tracks${out.unmatched ? ` and ${out.unmatched} unmatched ones (album-level tags only)` : ""}`;
            if (!immediately) {
                toast(`Staged ${note} as changeset #${out.changeset.id}. Review it under Changes → Staged.`);
            } else {
                apply.textContent = "Applying…";
                const job = await finished(await api(`/changesets/${out.changeset.id}/apply`, { method: "POST" }));
                const r = job.result ?? {};
                if (job.status !== "succeeded" || r.conflicts || r.failed) {
                    toast(`Changeset #${out.changeset.id} was not fully applied: ${describe(job)}. See Changes → Applied.`, true);
                } else {
                    toast(`Applied ${r.done} file${r.done === 1 ? "" : "s"} from the release. Undo is under Changes → Applied (#${out.changeset.id}).`);
                }
                window.dispatchEvent(new Event("overture:changed"));
            }
            window.dispatchEvent(new Event("overture:badges"));
            modal.close();
        } catch (err) {
            toast(err.message, true);
            apply.textContent = "Apply";
            renderPreview();
        }
    };
    apply.onclick = () => submit(true);
    stage.onclick = () => submit(false);

    function reviewStep() {
        if (!selected) return;
        coverSha = null; // a cover belongs to one release: tick it again after choosing
        const boxes = status.fields.map((f) =>
            h(
                "label",
                { class: "check" },
                h("input", {
                    type: "checkbox",
                    checked: chosen.has(f),
                    onchange: (e) => {
                        e.target.checked ? chosen.add(f) : chosen.delete(f);
                        remember();
                        refreshPreview();
                    },
                }),
                ` ${FIELD_LABELS[f] ?? f}`,
            ),
        );
        const coverBox = h("input", { type: "checkbox", checked: wantCover });
        const coverNote = h("span", { class: "muted" });
        const setCover = async () => {
            coverNote.textContent = "";
            coverNote.className = "muted";
            if (!coverBox.checked) {
                coverSha = null;
            } else {
                coverNote.textContent = "downloading…";
                try {
                    if (!covers.has(selected.id)) covers.set(selected.id, (await api(`/enrich/cover${qs({ release_id: selected.id })}`, { method: "POST" })).sha);
                    coverSha = covers.get(selected.id);
                    coverNote.textContent = "";
                } catch (err) {
                    coverBox.checked = false;
                    coverNote.textContent = err.message;
                    coverNote.className = "s-failed";
                }
            }
            refreshPreview();
        };
        coverBox.addEventListener("change", () => {
            wantCover = coverBox.checked;
            remember();
            setCover();
        });
        boxes.push(h("label", { class: "check" }, coverBox, " Cover art (Cover Art Archive) ", coverNote));
        footer(hint, h("span", { class: "spacer" }), apply, stage, h("button", { onclick: releaseStep }, "Back"), closeButton());
        el.replaceChildren(
            steps(2),
            h(
                "div",
                { class: "picked" },
                h("strong", {}, selected.title),
                " ",
                h("span", { class: "muted" }, [selected.artists.join(", "), selected.date, selected.country].filter(Boolean).join(" · ")),
            ),
            h("h3", {}, "Take from the release"),
            h("div", { class: "checks" }, ...boxes),
            h("h3", {}, "Tracks"),
            table,
        );
        if (wantCover) setCover();
        else refreshPreview();
    }

    load();
}
