import { api } from "./api.js";
import { h } from "./dom.js";
import { describe } from "./jobs.js";
import { icon } from "./icons.js";
import { openModal } from "./modal.js";
import { session } from "./session.js";

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
const CHUNK = 5; // songs fingerprinted per request, so the dialog can show how far it is

/**
 * Identify songs by how they sound (AcoustID). Each song gets its best matches; you choose which to believe, what to
 * take from it (title, artists, MusicBrainz ids, and the release it is on) and Apply or Stage the result.
 */
export function openIdentify(selected, { toast }) {
    if (!session.canWrite) return toast("You cannot edit here.", true);
    const tracks = [...selected];
    if (!tracks.length) return toast("Select some songs first.", true);
    const modal = openModal({ title: tracks.length === 1 ? "Identify song" : `Identify ${plural(tracks.length, "song")}`, wide: true, xl: true });
    const body = modal.body;
    body.classList.add("identify-modal");
    const hint = h("span", { class: "muted modal-hint" });
    const apply = h("button", { class: "primary", disabled: true }, "Apply");
    const stage = h("button", { disabled: true }, "Stage");
    const error = h("div", { class: "err edit-error" });
    const take = { title: true, artists: true, ids: true, album: false };
    const results = new Map(); // track id -> {error, matches}
    const picked = new Map(); // track id -> {match index, release index, off}
    let busy = false;

    const close = () => modal.close();
    modal.footer.replaceChildren(h("span", { class: "spacer" }), h("button", { onclick: close }, "Close"));

    const cell = (text) => h("td", { class: "wrap" }, text);

    function patchFor(t) {
        const r = results.get(t.id);
        const pick = picked.get(t.id);
        if (!r?.matches.length || pick?.off) return null;
        const m = r.matches[pick?.match ?? 0];
        const release = m.releases[pick?.release ?? 0];
        const set = {};
        if (take.title && m.title) set.title = m.title;
        if (take.artists && m.artists.length) set.artists = m.artists;
        if (take.ids) {
            set.musicbrainz_recordingid = m.recording_id;
            if (release) set.musicbrainz_albumid = release.id;
        }
        if (take.album && release) {
            set.album = release.title;
            if (release.date) set.date = release.date;
        }
        return Object.keys(set).length ? { path: t.path, set, clear: [] } : null;
    }
    const patches = () => tracks.map(patchFor).filter(Boolean);

    function refresh() {
        const n = patches().length;
        hint.textContent = n ? `${plural(n, "song")} will change` : "Nothing chosen yet";
        apply.disabled = stage.disabled = busy || n === 0;
    }

    function draw() {
        const take_ = (key, label, title) =>
            h("label", { class: "check", title }, h("input", { type: "checkbox", checked: take[key], onchange: (e) => ((take[key] = e.target.checked), refresh()) }), ` ${label}`);
        const rows = tracks.map((t) => {
            const r = results.get(t.id);
            const name = t.title || t.path.split("/").pop();
            const mine = h("td", { class: "wrap" }, h("div", {}, name), h("div", { class: "muted" }, [t.artist, t.album].filter(Boolean).join(" · ")));
            if (!r) return h("tr", {}, mine, h("td", { colspan: 2, class: "muted" }, h("span", { class: "act-spin small" }), " waiting…"));
            if (!r.matches.length) return h("tr", {}, mine, h("td", { colspan: 2, class: "muted" }, r.error || "No match"));
            const pick = picked.get(t.id) ?? { match: 0, release: 0, off: false };
            picked.set(t.id, pick);
            const options = r.matches.map((m, i) => h("option", { value: i, selected: i === pick.match }, `${m.title} — ${m.artists.join(", ")}  (${Math.round(m.score * 100)}%)`));
            const matchSelect = h("select", { "aria-label": "Match", onchange: (e) => ((pick.match = Number(e.target.value)), (pick.release = 0), draw()) }, ...options);
            const m = r.matches[pick.match];
            const releaseSelect = m.releases.length
                ? h(
                      "select",
                      { "aria-label": "Release", onchange: (e) => ((pick.release = Number(e.target.value)), refresh()) },
                      ...m.releases.map((rel, i) => h("option", { value: i, selected: i === pick.release }, [rel.title, rel.date, rel.country].filter(Boolean).join(" · "))),
                  )
                : h("span", { class: "muted" }, "no release listed");
            return h(
                "tr",
                {},
                mine,
                h("td", { class: "wrap" }, matchSelect),
                h("td", { class: "wrap" }, releaseSelect),
                h("td", { class: "num" }, h("input", { type: "checkbox", checked: !pick.off, title: "Use this match", onchange: (e) => ((pick.off = !e.target.checked), refresh()) })),
            );
        });
        body.replaceChildren(
            h(
                "div",
                { class: "edit-top" },
                h(
                    "div",
                    { class: "edit-columns" },
                    h("span", { class: "muted" }, "Take"),
                    take_("title", "Title"),
                    take_("artists", "Artists"),
                    take_("ids", "MusicBrainz ids"),
                    take_("album", "Album and date of the release", "Also rename the album and set its date from the chosen release"),
                ),
            ),
            h(
                "div",
                { class: "edit-wrap" },
                h(
                    "table",
                    { class: "edit-table identify-table" },
                    h("thead", {}, h("tr", {}, h("th", {}, "Your song"), h("th", {}, "What it sounds like"), h("th", {}, "Release"), h("th", { class: "num" }, "Use"))),
                    h("tbody", {}, ...rows),
                ),
            ),
            error,
        );
        refresh();
    }

    async function submit(immediately) {
        busy = true;
        error.textContent = "";
        refresh();
        try {
            const cs = await api("/changesets", { method: "POST", body: { label: `Identify ${plural(patches().length, "song")} by sound`, patches: patches() } });
            if (!immediately) {
                toast(`Staged changeset #${cs.id}. Review it under Changes → Staged.`);
                window.dispatchEvent(new Event("overture:badges"));
                return close();
            }
            let job = await api(`/changesets/${cs.id}/apply`, { method: "POST" });
            while (job.status === "queued" || job.status === "running") {
                apply.textContent = job.total ? `Writing ${job.progress}/${job.total}…` : "Applying…";
                await wait(250);
                job = await api(`/jobs/${job.id}`);
            }
            const r = job.result ?? {};
            window.dispatchEvent(new Event("overture:changed"));
            window.dispatchEvent(new Event("overture:badges"));
            if (job.status !== "succeeded" || r.conflicts || r.failed) {
                error.textContent = `${describe(job)}. See Changes → Applied, changeset #${cs.id}.`;
                apply.textContent = "Apply";
                busy = false;
                return refresh();
            }
            toast(`Applied ${plural(r.done, "file")}. Undo is under Changes → Applied (#${cs.id}).`);
            close();
        } catch (err) {
            error.textContent = err.message;
            apply.textContent = "Apply";
            busy = false;
            refresh();
        }
    }
    apply.addEventListener("click", () => submit(true));
    stage.addEventListener("click", () => submit(false));

    async function run() {
        body.replaceChildren(h("div", { class: "cover-wait" }, h("span", { class: "act-spin" }), h("div", {}, h("strong", {}, "Checking AcoustID…"))));
        try {
            const status = await api("/enrich/status");
            if (!status.sources.acoustid) {
                const why = status.sources.acoustid_note ?? "it is not set up";
                return body.replaceChildren(
                    h(
                        "div",
                        { class: "match-empty" },
                        icon("alert"),
                        h("strong", {}, "AcoustID is not ready"),
                        h("div", { class: "muted" }, `${why}. See Settings → Integrations (the key) and docs/integrations.md (fpcalc).`),
                    ),
                );
            }
            draw();
            modal.footer.replaceChildren(hint, h("span", { class: "spacer" }), stage, apply, h("button", { onclick: close }, "Close"));
            for (let i = 0; i < tracks.length; i += CHUNK) {
                const part = tracks.slice(i, i + CHUNK);
                hint.textContent = `Listening to songs ${i + 1}–${Math.min(i + CHUNK, tracks.length)} of ${tracks.length}…`;
                const out = await api("/enrich/identify", { method: "POST", body: { track_ids: part.map((t) => t.id) } });
                for (const o of out) results.set(o.track_id, o);
                draw();
                hint.textContent = `Listened to ${Math.min(i + CHUNK, tracks.length)} of ${tracks.length}…`;
            }
            const found = [...results.values()].filter((r) => r.matches.length).length;
            refresh();
            if (!patches().length) hint.textContent = `${found} of ${tracks.length} songs recognised`;
        } catch (err) {
            body.replaceChildren(h("div", { class: "err pad" }, err.message));
        }
    }
    run();
}
