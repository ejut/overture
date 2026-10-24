import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { describe } from "./jobs.js";
import { icon } from "./icons.js";
import { FIELDS, describeValue } from "./logic.js";
import { fetchCovers, openCoverPicker } from "./coverpicker.js";
import { openModal } from "./modal.js";
import { session } from "./session.js";

export const FIELD_LABELS = {
    ids: "MusicBrainz IDs",
    title: "Track titles",
    artists: "Track artists",
    album: "Album title",
    album_artists: "Album artist",
    genres: "Genres and styles",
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
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

/**
 * Match an album to a MusicBrainz release in one dialog. The releases that MusicBrainz offers are listed on the
 * left; the one on top is chosen at once, and the right shows what it would change in your tracks. Picking another
 * release updates the right straight away, and every release has its own Apply button, so choosing and applying
 * is a single click. A strip of steps says what is happening (searching, comparing, downloading the cover,
 * writing files). When files changed, `overture:changed` tells the page behind to reload.
 */
export function openMatch(albumKey, { toast }) {
    const modal = openModal({ title: "Match album", wide: true, xl: true });
    const root = modal.body;
    root.classList.add("match-modal");

    let status = null;
    let source = "musicbrainz"; // or "discogs"
    let selected = null;
    let releases = [];
    let latestSearch = 0;
    let latestPreview = 0;
    let busy = false; // writing: nothing else may change
    const chosen = new Set();
    let coverSha = null; // the selected release's cover, once fetched
    let wantCover = false; // remembered: the cover art box stays ticked between releases
    const covers = new Map(); // release id → fetched cover, so choosing twice does not download twice
    let preview = null;
    let pending = false;
    const remember = () => {
        try {
            localStorage.setItem(CHOICES_KEY, JSON.stringify([...chosen, ...(wantCover ? ["cover"] : [])]));
        } catch {
            /* the choices just do not stick */
        }
    };

    // ---- the strip of steps: what is going on right now -------------------------------------------------------

    const STEP_LABELS = { search: "Search", compare: "Compare with your tracks", cover: "Cover art", write: "Write changes" };
    const steps = new Map(); // key → {state: "run" | "done" | "fail", note}
    const strip = h("ol", { class: "match-steps", "aria-live": "polite" });
    function step(key, state, note = "") {
        if (!state) steps.delete(key);
        else steps.set(key, { state, note });
        strip.replaceChildren(
            ...[...steps].map(([k, s]) =>
                h(
                    "li",
                    { class: `ms ms-${s.state}` },
                    h("span", { class: "ms-mark" }, s.state === "run" ? h("span", { class: "act-spin small" }) : icon(s.state === "done" ? "check" : "alert")),
                    h(
                        "span",
                        { class: "ms-text" },
                        h("strong", {}, k === "search" ? `Search ${source === "discogs" ? "Discogs" : "MusicBrainz"}` : STEP_LABELS[k]),
                        s.note ? h("span", { class: "muted" }, s.note) : null,
                    ),
                ),
            ),
        );
    }

    // ---- search form and releases (left) ---------------------------------------------------------------------

    const artistInput = h("input", { placeholder: "Artist", spellcheck: "false", "aria-label": "Artist" });
    const albumInput = h("input", { placeholder: "Album", spellcheck: "false", "aria-label": "Album" });
    const yearInput = h("input", { placeholder: "Year", maxlength: 4, "aria-label": "Year", title: "Releases from this year are listed first" });
    const searchBox = h(
        "form",
        { class: "match-search" },
        h("div", { class: "match-search-fields" }, artistInput, albumInput, yearInput),
        h("button", { type: "submit", class: "match-search-go", title: "Search again" }, icon("search"), "Search"),
    );
    searchBox.addEventListener("submit", (e) => {
        e.preventDefault();
        if (!busy) search();
    });
    const sourceSwitch = h("div", { class: "segmented match-sources", role: "radiogroup", "aria-label": "Where to look" });
    function drawSources() {
        const options = [
            ["musicbrainz", "MusicBrainz"],
            ["discogs", "Discogs"],
        ];
        sourceSwitch.hidden = !status?.sources?.discogs;
        sourceSwitch.replaceChildren(
            ...options.map(([id, name]) =>
                h(
                    "button",
                    {
                        type: "button",
                        role: "radio",
                        "aria-checked": String(source === id),
                        class: source === id ? "on" : "",
                        onclick: () => {
                            if (busy || source === id) return;
                            source = id;
                            covers.clear();
                            drawSources();
                            search();
                        },
                    },
                    name,
                ),
            ),
        );
    }
    const list = h("div", { class: "match-list", role: "listbox", "aria-label": "Releases" });
    const listHead = h("div", { class: "match-list-head" });

    const label = () => [artistInput.value.trim(), albumInput.value.trim()].filter(Boolean).join(" – ") || "this album";

    async function search() {
        const mine = ++latestSearch;
        selected = null;
        preview = null;
        coverSha = null;
        releases = [];
        step("search", "run", `looking for “${label()}”…`);
        step("compare", null);
        step("cover", null);
        listHead.textContent = "Searching…";
        list.replaceChildren(...Array.from({ length: 4 }, () => h("div", { class: "match-card skeleton" }, h("span", { class: "thumb none" }), h("div", { class: "sk-lines" }, h("i"), h("i")))));
        drawRight();
        try {
            const found = await api(`/enrich/candidates${qs({ album_key: albumKey, artist: artistInput.value, album: albumInput.value, year: yearInput.value, source })}`);
            if (mine !== latestSearch) return;
            releases = found;
            step("search", "done", `${plural(found.length, "release")} for “${label()}”`);
            renderReleases();
            if (found.length) await choose(found[0]);
        } catch (err) {
            if (mine !== latestSearch) return;
            step("search", "fail", err.message);
            listHead.textContent = "";
            list.replaceChildren(h("div", { class: "err pad" }, err.message));
        }
    }

    const fit = (c) => {
        if (!c.checked) return h("span", { class: "fit-pill low", title: "Not compared with your tracks yet: choose it to see" }, "—");
        const ratio = c.total ? c.matched / c.total : 0;
        return h(
            "span",
            { class: `fit-pill ${ratio >= 0.9 ? "high" : ratio >= 0.5 ? "mid" : "low"}`, title: `${c.matched} of your ${c.total} tracks match tracks on this release` },
            `${c.matched}/${c.total}`,
        );
    };

    function renderReleases() {
        if (!releases.length) {
            listHead.textContent = "";
            list.replaceChildren(
                h(
                    "div",
                    { class: "match-empty" },
                    h("strong", {}, "No release found"),
                    h("div", { class: "muted" }, "MusicBrainz has nothing for that artist and album. Try just the album title, or leave the artist empty."),
                ),
            );
            return;
        }
        listHead.textContent = `${plural(releases.length, "release")}, best match first`;
        list.replaceChildren(
            ...releases.map((c) => {
                const card = h(
                    "div",
                    { class: "match-card", role: "option", tabindex: "0", "data-id": c.id, onclick: (e) => !e.target.closest("a, button") && !busy && choose(c) },
                    thumb(c),
                    h(
                        "div",
                        { class: "match-card-text" },
                        h("div", { class: "match-card-title" }, c.title),
                        h("div", { class: "muted match-card-artist" }, c.artists.join(", ")),
                        h("div", { class: "match-card-meta muted" }, [c.date, c.country, plural(c.track_count, "track")].filter(Boolean).join(" · ")),
                    ),
                    h(
                        "div",
                        { class: "match-card-side" },
                        fit(c),
                        session.canWrite
                            ? h("button", { class: "primary match-card-apply", title: "Choose this release and write its tags now", onclick: () => !busy && applyRelease(c) }, "Apply")
                            : null,
                    ),
                );
                card.addEventListener("keydown", (e) => {
                    if (e.key === "Enter" && e.target === card) choose(c);
                    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                        const i = releases.indexOf(c) + (e.key === "ArrowDown" ? 1 : -1);
                        if (releases[i]) {
                            e.preventDefault();
                            choose(releases[i]);
                            list.querySelector(`[data-id="${releases[i].id}"]`)?.focus();
                        }
                    }
                });
                return card;
            }),
        );
        markSelected();
    }

    const thumb = (c) => {
        const none = () => h("span", { class: "thumb none" }, "♪");
        const img = h("img", { class: "thumb", loading: "lazy", alt: "", src: `/api/enrich/release-art${qs({ release_id: c.id })}` });
        img.addEventListener("error", () => img.replaceWith(none()));
        return img;
    };

    function markSelected() {
        list.querySelectorAll(".match-card[data-id]").forEach((n) => {
            const on = n.dataset.id === selected?.id;
            n.classList.toggle("sel", on);
            n.setAttribute("aria-selected", String(on));
            if (on) n.scrollIntoView({ block: "nearest" });
        });
    }

    // ---- the chosen release, what to take, what changes (right) ----------------------------------------------

    const right = h("div", { class: "match-right" });
    const apply = h("button", { class: "primary" }, "Apply");
    const stage = h("button", {}, "Stage");
    const hint = h("span", { class: "muted modal-hint" });
    const table = h("div", { class: "match-table" });
    const takeBoxes = h("div", { class: "checks" });
    const coverNote = h("span", { class: "muted" });
    const head = h("div", { class: "match-picked" });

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

    const changedCount = () => (preview ? preview.tracks.filter((t) => t.changes.length).length : 0);
    const somethingChosen = () => chosen.size > 0 || !!coverSha;
    const canApply = () => !!preview && !pending && !busy && changedCount() > 0 && somethingChosen() && session.canWrite;

    function drawRight() {
        if (!selected) {
            head.replaceChildren();
            takeBoxes.replaceChildren();
            table.replaceChildren(
                releases.length || steps.get("search")?.state !== "run"
                    ? h("div", { class: "match-empty" }, h("strong", {}, "Nothing chosen"), h("div", { class: "muted" }, "Pick a release on the left to see what it would change."))
                    : h("div", { class: "match-empty muted" }, "Waiting for MusicBrainz…"),
            );
            updateButtons();
            return;
        }
        drawHead();
        renderPreview();
        updateButtons();
    }

    function drawHead() {
        if (!selected) return;
        const extra = [preview?.label, preview?.catalog_number].filter(Boolean).join(" · ");
        head.replaceChildren(
            h(
                "div",
                {},
                h("strong", {}, selected.title),
                " ",
                h("span", { class: "muted" }, [selected.artists.join(", "), selected.date, selected.country].filter(Boolean).join(" · ")),
                extra ? h("div", { class: "muted match-extra" }, extra) : null,
                preview?.genres?.length ? h("div", { class: "muted match-extra" }, `Genres: ${preview.genres.join(", ")}`) : null,
            ),
            source === "discogs"
                ? h("a", { class: "match-mb", href: `https://www.discogs.com/release/${selected.id}`, target: "_blank", rel: "noopener" }, "Open on Discogs ↗")
                : h("a", { class: "match-mb", href: `https://musicbrainz.org/release/${selected.id}`, target: "_blank", rel: "noopener" }, "Open on MusicBrainz ↗"),
        );
    }

    function updateButtons() {
        const ok = canApply();
        apply.disabled = stage.disabled = !ok;
        hint.textContent = busy
            ? ""
            : !selected
              ? ""
              : !somethingChosen()
                ? "Choose at least one thing to take."
                : pending
                  ? "Comparing…"
                  : preview
                    ? changedCount()
                        ? `${changedCount()} of ${plural(preview.tracks.length, "track")} ${changedCount() === 1 ? "changes" : "change"}`
                        : "Nothing would change with these settings."
                    : "";
    }

    function renderPreview() {
        table.classList.toggle("stale", pending || !somethingChosen());
        if (!preview) {
            if (pending) table.replaceChildren(h("div", { class: "match-empty muted" }, h("span", { class: "act-spin" }), " Working out the changes…"));
            return;
        }
        const note = [];
        const unmatched = preview.tracks.filter((t) => !t.remote).length;
        if (unmatched) note.push(h("div", { class: "muted match-note" }, `${plural(unmatched, "track")} of yours match no track on the release: they only get the album-level tags.`));
        if (preview.unmatched_remote.length)
            note.push(
                h(
                    "div",
                    { class: "muted match-note" },
                    `The release has ${plural(preview.unmatched_remote.length, "more track")} that you do not have: ${preview.unmatched_remote.map((r) => r.title).join(", ")}.`,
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

    function drawBoxes() {
        const boxes = status.fields
            .filter((f) => !(f === "ids" && source === "discogs"))
            .map((f) =>
                h(
                    "label",
                    { class: "check" },
                    h("input", {
                        type: "checkbox",
                        checked: chosen.has(f),
                        disabled: busy,
                        onchange: (e) => {
                            e.target.checked ? chosen.add(f) : chosen.delete(f);
                            remember();
                            refreshPreview();
                        },
                    }),
                    ` ${FIELD_LABELS[f] ?? f}`,
                ),
            );
        const coverBox = h("input", { type: "checkbox", checked: wantCover, disabled: busy });
        coverBox.addEventListener("change", async () => {
            wantCover = coverBox.checked;
            remember();
            await ensureCover();
            await refreshPreview();
        });
        boxes.push(
            h("label", { class: "check" }, coverBox, " Cover art ", coverNote),
            h("button", { type: "button", class: "link cover-choose", disabled: busy, onclick: pickCover }, "Choose a cover…"),
        );
        takeBoxes.replaceChildren(...boxes);
    }

    /** The selected release's cover, downloaded once, when the cover box is ticked. */
    async function ensureCover() {
        coverNote.textContent = "";
        coverNote.className = "muted";
        if (!wantCover || !selected) {
            coverSha = null;
            step("cover", null);
            return;
        }
        const release = selected;
        if (!covers.has(release.id)) {
            step("cover", "run", `downloading the cover of “${release.title}”…`);
            coverNote.textContent = "downloading…";
        }
        try {
            if (!covers.has(release.id)) covers.set(release.id, await firstCover(release));
            if (release !== selected) return;
            coverSha = covers.get(release.id);
            coverNote.textContent = "";
            step("cover", "done", "downloaded");
        } catch (err) {
            if (release !== selected) return;
            coverSha = null;
            coverNote.textContent = err.message;
            coverNote.className = "s-failed";
            step("cover", "fail", err.message);
        }
    }

    /** The release's own cover (the Cover Art Archive for MusicBrainz), or the first one any other source has. */
    async function firstCover(release) {
        const mb = source === "musicbrainz";
        let failure = null;
        if (mb) {
            try {
                return (await api(`/enrich/cover${qs({ release_id: release.id })}`, { method: "POST" })).sha;
            } catch (err) {
                failure = err;
            }
        }
        const found = await fetchCovers({ artist: release.artists[0] ?? "", album: release.title, releaseId: mb ? release.id : undefined }).catch(() => []);
        if (found.length) return found[0].sha;
        throw failure ?? new Error("No cover found at any of the sources");
    }

    /** Choose the cover from every source's offer instead of taking the first. */
    async function pickCover() {
        const release = selected;
        const sha = await openCoverPicker({ artist: release.artists[0] ?? "", album: release.title, releaseId: source === "musicbrainz" ? release.id : undefined });
        if (!sha || release !== selected) return;
        covers.set(release.id, sha);
        wantCover = true;
        remember();
        drawBoxes();
        await ensureCover();
        await refreshPreview();
    }

    async function refreshPreview() {
        const mine = ++latestPreview;
        const release = selected;
        preview = null;
        pending = somethingChosen();
        renderPreview();
        updateButtons();
        if (!pending) return;
        step("compare", "run", `checking your tracks against “${release.title}”…`);
        try {
            // "," stands for no field groups (an absent parameter would mean the defaults)
            const out = await api(`/enrich/preview${qs({ album_key: albumKey, release_id: release.id, fields: [...chosen].join(",") || ",", cover_sha: coverSha, source })}`);
            if (mine !== latestPreview) return;
            preview = out;
            pending = false;
            drawHead();
            const matched = out.tracks.filter((t) => t.remote).length;
            const n = changedCount();
            step("compare", "done", `${matched} of ${plural(out.tracks.length, "track")} matched, ${n ? `${plural(n, "track")} would change` : "nothing would change"}`);
            // remember how well this release fits, for its card
            const c = releases.find((r) => r.id === release.id);
            if (c && !c.checked) {
                c.checked = true;
                c.matched = matched;
                c.total = out.tracks.length;
                const old = list.querySelector(`[data-id="${c.id}"] .fit-pill`);
                if (old) old.replaceWith(fit(c));
            }
        } catch (err) {
            if (mine !== latestPreview) return;
            pending = false;
            step("compare", "fail", err.message);
            table.replaceChildren(h("div", { class: "err pad" }, err.message));
        }
        renderPreview();
        updateButtons();
    }

    /** Make `c` the selected release: the right side follows at once. */
    async function choose(c) {
        if (busy) return;
        if (selected?.id === c.id && (preview || pending)) return;
        selected = c;
        coverSha = null;
        markSelected();
        drawBoxes();
        drawRight();
        await ensureCover();
        await refreshPreview();
    }

    // ---- writing ---------------------------------------------------------------------------------------------

    function setBusy(on) {
        busy = on;
        list.classList.toggle("locked", on);
        right.classList.toggle("locked", on);
        searchBox.querySelectorAll("input, button").forEach((n) => (n.disabled = on));
        takeBoxes.querySelectorAll("input").forEach((n) => (n.disabled = on));
        updateButtons();
    }

    /** Create the changeset; with `immediately`, apply it and follow the job until it is written. */
    async function submit(immediately) {
        const release = selected;
        setBusy(true);
        apply.textContent = immediately ? "Applying…" : "Staging…";
        try {
            step("write", "run", "preparing the changes…");
            const out = await api(`/enrich/stage${qs({ source })}`, { method: "POST", body: { album_key: albumKey, release_id: release.id, fields: [...chosen], cover_sha: coverSha } });
            const note = `${plural(out.matched, "matched track")}${out.unmatched ? ` and ${plural(out.unmatched, "unmatched one")} (album-level tags only)` : ""}`;
            if (!immediately) {
                step("write", "done", `staged as changeset #${out.changeset.id}`);
                toast(`Staged ${note} as changeset #${out.changeset.id}. Review it under Changes → Staged.`);
            } else {
                let job = await api(`/changesets/${out.changeset.id}/apply`, { method: "POST" });
                while (job.status === "queued" || job.status === "running") {
                    step("write", "run", job.total ? `writing files, ${job.progress} of ${job.total}…` : "writing files…");
                    await wait(300);
                    job = await api(`/jobs/${job.id}`);
                }
                const r = job.result ?? {};
                if (job.status !== "succeeded" || r.conflicts || r.failed) {
                    step("write", "fail", describe(job));
                    toast(`Changeset #${out.changeset.id} was not fully applied: ${describe(job)}. See Changes → Applied.`, true);
                } else {
                    step("write", "done", `${plural(r.done, "file")} written`);
                    toast(`Applied ${plural(r.done, "file")} from the release. Undo is under Changes → Applied (#${out.changeset.id}).`);
                }
                window.dispatchEvent(new Event("overture:changed"));
            }
            window.dispatchEvent(new Event("overture:badges"));
            await wait(350); // let the last step show before the dialog goes
            modal.close();
        } catch (err) {
            step("write", "fail", err.message);
            toast(err.message, true);
            apply.textContent = "Apply";
            setBusy(false);
        }
    }

    /** One click on a release: choose it, see its changes, write them. Stops short when nothing would change. */
    async function applyRelease(c) {
        await choose(c);
        if (selected?.id !== c.id) return;
        if (!canApply()) {
            toast(!somethingChosen() ? "Choose at least one thing to take." : "Nothing would change with this release and these settings.", true);
            return;
        }
        submit(true);
    }

    apply.addEventListener("click", () => canApply() && submit(true));
    stage.addEventListener("click", () => canApply() && submit(false));

    // ---- start -----------------------------------------------------------------------------------------------

    async function load() {
        root.replaceChildren(h("div", { class: "match-empty muted" }, h("span", { class: "act-spin" }), " Getting ready…"));
        modal.footer.replaceChildren(h("span", { class: "spacer" }), h("button", { onclick: () => modal.close() }, "Close"));
        try {
            status = await api("/enrich/status");
            if (!status.configured) return root.replaceChildren(h("div", { class: "err pad" }, status.message));
            const saved = savedChoices();
            (saved ? saved.filter((f) => status.fields.includes(f)) : status.default_fields).forEach((f) => chosen.add(f));
            wantCover = !!saved?.includes("cover");
            const guess = await api(`/enrich/guess${qs({ album_key: albumKey })}`);
            artistInput.value = guess.artist;
            albumInput.value = guess.album;
            yearInput.value = guess.year;
            right.replaceChildren(strip, head, h("h3", {}, "Take from the release"), takeBoxes, h("h3", {}, "Tracks"), table);
            root.replaceChildren(h("div", { class: "match-left" }, sourceSwitch, searchBox, listHead, list), right);
            drawSources();
            modal.footer.replaceChildren(hint, h("span", { class: "spacer" }), stage, apply, h("button", { onclick: () => modal.close() }, "Close"));
            if (!session.canWrite) stage.hidden = apply.hidden = true;
            drawRight();
            await search();
        } catch (err) {
            root.replaceChildren(h("div", { class: "err pad" }, err.message));
        }
    }

    load();
}
