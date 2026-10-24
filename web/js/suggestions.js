import { api, qs } from "./api.js";
import { fill, h } from "./dom.js";
import { FIELD_LABELS, openMatch } from "./match.js";
import { session } from "./session.js";

const PAGE = 100;
const FIELDS_KEY = "overture.suggestFields";

function savedFields() {
    try {
        const saved = JSON.parse(localStorage.getItem(FIELDS_KEY));
        if (Array.isArray(saved)) return saved;
    } catch {}
    return ["ids"];
}

function saveFields(fields) {
    try {
        localStorage.setItem(FIELDS_KEY, JSON.stringify([...fields]));
    } catch {}
}

/** Confident MusicBrainz matches found in the background; accept them in bulk as one changeset. */
export function suggestionsView({ toast, jobs }) {
    const header = h("div", { class: "match-bar" });
    const body = h("tbody");
    const more = h("button", { style: "display:none" }, "Load more");
    const chosen = new Set();
    const fields = new Set(savedFields());
    const tools = h("div", { class: "table-tools" });
    let state = null; // /enrich/state: how far the library is from having release ids
    const startLookup = (retry) =>
        guard(async () => {
            jobs.track(await api(`/enrich/suggest${qs({ retry: retry ? "true" : undefined })}`, { method: "POST" }));
            toast("Looking for matches in the background. This takes a while (about a second per request); you can keep working.");
        })();
    const findButton = h("button", { class: "primary big", onclick: () => startLookup(false) }, "Find matches");
    const stateBox = h("section", { class: "panel state-panel" });
    const fieldBar = h("section", { class: "panel take-panel" });
    let fieldNames = [];
    let status = "open";
    let after = 0;
    let counts = {};
    let afterKey = ""; // cursor of the Unmatched tab (an album key)
    let unmatchedTotal = 0;

    const guard = (fn) => async () => {
        try {
            await fn();
        } catch (err) {
            toast(err.message, true);
        }
    };

    const setAll = (on) =>
        body.querySelectorAll("input[type=checkbox]:not(:disabled)").forEach((b) => {
            if (b.checked === on) return;
            b.checked = on;
            b.dispatchEvent(new Event("change"));
        });

    const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;

    /** The state of the library: a bar of albums by state, and what can be done about the rest. */
    function renderState() {
        updateFind();
        if (!state) return fill(stateBox);
        const st = state;
        const none = st.suggested_open + st.suggested_accepted + st.suggested_rejected + st.tried_not_found + st.tried_unclear + st.too_few + st.untitled + st.to_look_up;
        const segments = [
            ["matched", "Matched", st.matched],
            ["partial", "Some tracks only", st.partial],
            ["accepted", "Accepted", st.suggested_accepted],
            ["open", "Suggested", st.suggested_open],
            ["lookup", "To look up", st.to_look_up],
            ["tried", "No match found", st.tried_not_found + st.tried_unclear],
            ["rejected", "Rejected", st.suggested_rejected],
            ["skipped", "Skipped", st.too_few + st.untitled],
        ].filter(([, , n]) => n > 0);
        const pct = st.albums ? Math.round((st.matched / st.albums) * 100) : 0;
        const action = (title, text, button) => h("div", { class: "state-action" }, h("div", {}, h("strong", {}, title), h("div", { class: "muted" }, text)), button);
        const actions = [];
        if (session.canWrite) {
            actions.push(
                action(
                    st.to_look_up ? `Look up ${plural(st.to_look_up, "album")}` : "Nothing new to look up",
                    st.to_look_up
                        ? "Albums with a title and at least 3 tracks that have no release id and have not been tried yet."
                        : "Every album that can be searched has an id, a suggestion or a recorded attempt.",
                    h("button", { class: "primary", disabled: !st.to_look_up, onclick: () => startLookup(false) }, "Find matches"),
                ),
            );
            if (st.tried_not_found + st.tried_unclear)
                actions.push(
                    action(
                        `${plural(st.tried_not_found + st.tried_unclear, "album")} found no match`,
                        "They are not searched again until you ask: worth it after fixing their tags, or when MusicBrainz gains releases.",
                        h("button", { onclick: () => startLookup(true) }, "Search them again"),
                    ),
                );
            if (st.completable)
                actions.push(
                    action(
                        `${plural(st.completable, "album")} with some ids missing`,
                        `${plural(st.tracks_without_id, "track")} lack the release id their album's other tracks have. No search is needed.`,
                        h(
                            "button",
                            {
                                onclick: guard(async () => {
                                    const out = await api("/enrich/complete", { method: "POST" });
                                    toast(`Staged the missing ids of ${plural(out.albums, "album")} (${plural(out.tracks, "track")}). Review them under Changes → Staged.`);
                                    location.hash = `#/staged?id=${out.changeset.id}`;
                                }),
                            },
                            "Fill in the ids",
                        ),
                    ),
                );
        }
        fill(
            stateBox,
            h(
                "div",
                { class: "state-head" },
                h("div", { class: "state-big" }, `${pct}%`, h("span", { class: "muted" }, ` of ${plural(st.albums, "album")} are tied to MusicBrainz`)),
                h("div", { class: "muted" }, none ? `${plural(none, "album")} have no release id yet.` : st.albums ? "Every album has a release id." : "No albums yet: scan the library first."),
            ),
            segments.length
                ? h(
                      "div",
                      { class: "state-bar", role: "img", "aria-label": segments.map(([, label, n]) => `${label}: ${n}`).join(", ") },
                      ...segments.map(([key, label, n]) => h("span", { class: `seg seg-${key}`, style: `flex:${n}`, title: `${label}: ${n.toLocaleString()}` })),
                  )
                : null,
            h(
                "div",
                { class: "state-legend" },
                ...segments.map(([key, label, n]) => h("span", { class: "legend-item" }, h("i", { class: `seg-${key}` }), `${label} `, h("b", {}, n.toLocaleString()))),
            ),
            st.too_few || st.untitled
                ? h(
                      "div",
                      { class: "muted state-note" },
                      [st.too_few ? `${plural(st.too_few, "album")} have fewer than 3 tracks` : null, st.untitled ? `${plural(st.untitled, "album")} have no album title` : null]
                          .filter(Boolean)
                          .join(" and "),
                      ": they are skipped, because singles and tags that are not there cannot be looked up safely. Match them by hand from the No match tab.",
                  )
                : null,
            ...(actions.length ? [h("div", { class: "state-actions" }, ...actions)] : []),
        );
    }

    function updateFind() {
        const n = state?.to_look_up;
        findButton.disabled = n === 0;
        findButton.textContent = n ? `Find matches (${n.toLocaleString()})` : "Find matches";
        findButton.title =
            n === 0
                ? "Every album that can be searched has already been looked up"
                : n
                  ? `Search MusicBrainz for ${plural(n, "album")} without a release id`
                  : "Look for confident MusicBrainz matches for albums without a release id";
    }

    async function loadState() {
        try {
            state = await api("/enrich/state");
        } catch {
            state = null;
        }
        renderState();
    }

    function renderHeader() {
        tools.replaceChildren(
            ...(session.canWrite && status === "open" ? [h("button", { onclick: () => setAll(true) }, "Select all"), h("button", { onclick: () => setAll(false) }, "Select none")] : []),
        );
        const tab = (id, label) =>
            h(
                "button",
                {
                    role: "tab",
                    "aria-selected": String(status === id),
                    class: status === id ? "on" : "",
                    onclick: () => {
                        if (status === id) return;
                        status = id;
                        reset();
                    },
                },
                label,
                h("span", { class: "tab-count" }, String(id === "unmatched" ? unmatchedTotal : (counts[id] ?? 0))),
            );
        header.replaceChildren(
            ...[
                h("div", { class: "segmented", role: "tablist" }, tab("open", "Open"), tab("accepted", "Accepted"), tab("rejected", "Rejected"), tab("unmatched", "No match")),
                h("span", { class: "spacer" }),
                session.canWrite
                    ? [
                          status === "open"
                              ? [h("button", { onclick: guard(() => act("reject")) }, "Reject selected"), h("button", { class: "primary", onclick: guard(accept) }, "Accept selected")]
                              : null,
                      ]
                    : null,
            ]
                .flat(Infinity)
                .filter(Boolean),
        );
    }

    function renderFields() {
        const show = session.canWrite && status === "open" && fieldNames.length;
        fieldBar.style.display = show ? "" : "none";
        fieldBar.replaceChildren(
            h("h3", {}, "When accepting, take"),
            h(
                "div",
                { class: "checks" },
                ...[...fieldNames, "cover"].map((f) =>
                    h(
                        "label",
                        { class: "check" },
                        h("input", {
                            type: "checkbox",
                            checked: fields.has(f),
                            onchange: (e) => {
                                e.target.checked ? fields.add(f) : fields.delete(f);
                                saveFields(fields);
                            },
                        }),
                        ` ${FIELD_LABELS[f] ?? f}`,
                    ),
                ),
            ),
        );
    }

    async function accept() {
        if (!chosen.size) return toast("Select some suggestions first", true);
        if (!fields.size) return toast("Choose at least one thing to take from the releases", true);
        const out = await api("/enrich/suggestions/accept", {
            method: "POST",
            body: { ids: [...chosen], fields: [...fields].filter((f) => fieldNames.includes(f)), cover: fields.has("cover") },
        });
        toast(`Staged ${out.matched} tracks from ${chosen.size} albums${fields.has("cover") ? `, ${out.covers} with album art` : ""}`);
        location.hash = `#/staged?id=${out.changeset.id}`;
    }

    async function act(kind) {
        if (!chosen.size) return toast("Select some suggestions first", true);
        await api(`/enrich/suggestions/${kind}`, {
            method: "POST",
            body: { ids: [...chosen] },
        });
        chosen.clear();
        window.dispatchEvent(new Event("overture:badges"));
        reset();
    }

    const fitPill = (fit) => {
        const pct = Math.round(Math.min(fit, 1) * 100);
        return h("span", { class: `fit-pill ${pct >= 90 ? "high" : pct >= 70 ? "mid" : "low"}` }, `${pct}%`);
    };

    // A cover thumbnail that falls back to the empty cover when there is no image.
    const thumb = (src) => {
        const none = () => h("div", { class: "thumb none" }, "♪");
        const img = h("img", { class: "thumb", loading: "lazy", alt: "", src });
        img.addEventListener("error", () => img.replaceWith(none()));
        return img;
    };

    function row(s) {
        const box = h("input", {
            type: "checkbox",
            disabled: status !== "open" || !session.canWrite,
        });
        box.addEventListener("change", () => (box.checked ? chosen.add(s.id) : chosen.delete(s.id)));
        return h(
            "tr",
            {},
            h("td", {}, box),
            h(
                "td",
                { class: "wrap" },
                h(
                    "div",
                    { class: "with-thumb" },
                    thumb(`/api/albums/art${qs({ album_key: s.album_key, size: 64 })}`),
                    h("div", {}, h("div", {}, s.album), h("div", { class: "muted" }, s.album_key.split("|")[0])),
                ),
            ),
            h(
                "td",
                { class: "wrap" },
                h(
                    "div",
                    { class: "with-thumb" },
                    thumb(`/api/enrich/release-art${qs({ release_id: s.release_id })}`),
                    h(
                        "div",
                        {},
                        h(
                            "a",
                            {
                                href: `https://musicbrainz.org/release/${s.release_id}`,
                                target: "_blank",
                                rel: "noopener",
                            },
                            s.release_title,
                        ),
                        " ",
                        h("span", { class: "muted" }, s.release_artists.join(", ")),
                    ),
                ),
            ),
            h("td", {}, s.release_date ?? ""),
            h("td", { class: "num" }, s.track_count),
            h("td", { class: "num" }, fitPill(s.fit)),
            h("td", {}, h("a", { href: `#/tracks?album=${encodeURIComponent(s.album_key)}` }, "Tracks")),
        );
    }

    async function load() {
        if (!fieldNames.length) {
            const st = await api("/enrich/status");
            fieldNames = st.fields;
        }
        if (status === "unmatched") {
            const page = await api(`/enrich/unmatched${qs({ after: afterKey, limit: PAGE })}`);
            unmatchedTotal = page.total;
            body.append(...page.items.map(missRow));
            afterKey = page.next_after ?? afterKey;
            more.style.display = page.next_after ? "" : "none";
            if (!body.children.length) body.append(h("tr", {}, h("td", { colspan: 6, class: "empty" }, "Every album already has a MusicBrainz release id or a suggestion.")));
            counts = (await api("/enrich/suggestions?limit=1")).counts;
        } else {
            const page = await api(`/enrich/suggestions${qs({ status, after, limit: PAGE })}`);
            counts = page.counts;
            body.append(...page.items.map(row));
            after = page.next_after ?? after;
            more.style.display = page.next_after ? "" : "none";
            if (!body.children.length)
                body.append(h("tr", {}, h("td", { colspan: 7, class: "empty" }, status === "open" ? "No open suggestions. Press “Find matches” to look for some." : "Nothing here.")));
            if (status === "open" || !unmatchedTotal) unmatchedTotal = (await api("/enrich/unmatched?limit=1")).total;
        }
        setColumns();
        renderHeader();
        renderFields();
        loadState();
    }

    function reset() {
        body.replaceChildren();
        after = 0;
        afterKey = "";
        chosen.clear();
        guard(load)();
    }

    const colgroup = h("colgroup");
    const thead = h("thead");
    const table = h("table", { class: "grid" }, colgroup, thead, body);
    const COLUMNS = {
        suggestions: [
            ["", "28px"],
            ["Your album", "26%"],
            ["MusicBrainz release", null],
            ["Date", "90px"],
            ["Tracks", "56px", "num"],
            ["Fit", "56px", "num"],
            ["", "60px"],
        ],
        unmatched: [
            ["Album", "26%"],
            ["Tracks", "56px", "num"],
            ["Why there is no match", null],
            ["Closest release MusicBrainz offered", "30%"],
            ["", "110px"],
        ],
    };
    let shownColumns = "";
    function setColumns() {
        const kind = status === "unmatched" ? "unmatched" : "suggestions";
        if (kind === shownColumns) return;
        shownColumns = kind;
        colgroup.replaceChildren(...COLUMNS[kind].map(([, width]) => h("col", { style: width ? `width:${width}` : "" })));
        thead.replaceChildren(h("tr", {}, ...COLUMNS[kind].map(([label, , cls]) => h("th", { class: cls ?? "" }, label))));
    }
    setColumns();

    const REASONS = {
        untitled: "No album title",
        too_few: "Too few tracks",
        not_looked_up: "Not looked up yet",
        not_found: "Not on MusicBrainz",
        unclear: "Unclear",
    };

    /** An album the lookup could not match: why, and the closest release it saw. */
    function missRow(u) {
        const closest = u.best_title
            ? h(
                  "div",
                  { class: "with-thumb" },
                  thumb(`/api/enrich/release-art${qs({ release_id: u.best_release_id })}`),
                  h(
                      "div",
                      {},
                      h("a", { href: `https://musicbrainz.org/release/${u.best_release_id}`, target: "_blank", rel: "noopener" }, u.best_title),
                      " ",
                      h("span", { class: "muted" }, u.best_artists.join(", ")),
                      h(
                          "div",
                          { class: "muted miss-facts" },
                          u.matched != null ? `${u.matched}/${u.total} of your tracks match` : null,
                          u.release_tracks != null ? ` · ${u.release_tracks} on the release` : null,
                          u.best_fit != null ? ` · ${Math.round(u.best_fit * 100)}% fit` : null,
                      ),
                  ),
              )
            : h("span", { class: "muted" }, u.candidates ? `${u.candidates} releases, none comparable` : "—");
        return h(
            "tr",
            {},
            h(
                "td",
                { class: "wrap" },
                h(
                    "div",
                    { class: "with-thumb" },
                    thumb(`/api/albums/art${qs({ album_key: u.album_key, size: 64 })}`),
                    h("div", {}, h("div", {}, h("a", { href: `#/album/${encodeURIComponent(u.album_key)}` }, u.album || "(no album)")), h("div", { class: "muted" }, u.album_artist)),
                ),
            ),
            h("td", { class: "num" }, u.track_count),
            h(
                "td",
                { class: "wrap" },
                h("span", { class: `reason-pill r-${u.reason}` }, REASONS[u.reason] ?? u.reason),
                h("div", { class: "miss-detail" }, u.detail),
                u.checked_at ? h("div", { class: "muted miss-facts" }, `Looked up ${new Date(`${u.checked_at}Z`).toLocaleString()}`) : null,
            ),
            h("td", { class: "wrap" }, closest),
            h(
                "td",
                {},
                session.canWrite ? h("button", { onclick: () => openMatch(u.album_key, { toast }) }, "Match by hand…") : null,
                " ",
                h("a", { href: `#/tracks?album=${encodeURIComponent(u.album_key)}` }, "Tracks"),
            ),
        );
    }

    window.addEventListener("overture:changed", reset); // a hand-made match writes a release id: the album leaves this list
    more.addEventListener("click", guard(load));
    const el = h(
        "div",
        { class: "list page matches-page" },
        h(
            "div",
            { class: "page-head" },
            h(
                "div",
                {},
                h("h1", { class: "page-title" }, "Matches"),
                h(
                    "p",
                    { class: "muted lede" },
                    "Albums that MusicBrainz knows with high confidence. Accept the ones that look right and they are staged as one changeset to review. “No match” lists the albums the lookup could not settle, with the reason and the closest release it saw.",
                ),
            ),
            session.canWrite ? findButton : null,
        ),
        stateBox,
        header,
        fieldBar,
        tools,
        table,
        h("div", { class: "foot" }, more),
    );
    reset();
    return { el, reload: reset, destroy: () => window.removeEventListener("overture:changed", reset) };
}
