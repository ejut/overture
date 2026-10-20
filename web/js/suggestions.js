import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { FIELD_LABELS } from "./match.js";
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
    const fieldBar = h("section", { class: "panel take-panel" });
    let fieldNames = [];
    let status = "open";
    let after = 0;
    let counts = {};

    const guard = (fn) => async () => {
        try {
            await fn();
        } catch (err) {
            toast(err.message, true);
        }
    };

    function renderHeader() {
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
                h("span", { class: "tab-count" }, String(counts[id] ?? 0)),
            );
        header.replaceChildren(
            ...[
                h("div", { class: "segmented", role: "tablist" }, tab("open", "Open"), tab("accepted", "Accepted"), tab("rejected", "Rejected")),
                h("span", { class: "spacer" }),
                session.canWrite
                    ? [
                          h(
                              "button",
                              {
                                  title: "Look for confident MusicBrainz matches for albums without a release id",
                                  onclick: guard(async () => {
                                      jobs.track(await api("/enrich/suggest", { method: "POST" }));
                                      toast("Looking for matches in the background. This takes a while (about a second per request); you can keep working.");
                                  }),
                              },
                              "Find matches",
                          ),
                          status === "open"
                              ? [
                                    h(
                                        "button",
                                        {
                                            onclick: () => {
                                                body.querySelectorAll("input[type=checkbox]").forEach((b) => {
                                                    b.checked = true;
                                                    b.dispatchEvent(new Event("change"));
                                                });
                                            },
                                        },
                                        "Select shown",
                                    ),
                                    h("button", { onclick: guard(() => act("reject")) }, "Reject selected"),
                                    h("button", { class: "primary", onclick: guard(accept) }, "Accept selected"),
                                ]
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
                ...fieldNames.map((f) =>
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
            body: { ids: [...chosen], fields: [...fields].filter((f) => fieldNames.includes(f)) },
        });
        toast(`Staged ${out.matched} tracks from ${chosen.size} albums`);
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
        const page = await api(`/enrich/suggestions${qs({ status, after, limit: PAGE })}`);
        counts = page.counts;
        body.append(...page.items.map(row));
        after = page.next_after ?? after;
        more.style.display = page.next_after ? "" : "none";
        if (!body.children.length)
            body.append(h("tr", {}, h("td", { colspan: 7, class: "empty" }, status === "open" ? "No open suggestions. Press “Find matches” to look for some." : "Nothing here.")));
        renderHeader();
        renderFields();
    }

    function reset() {
        body.replaceChildren();
        after = 0;
        chosen.clear();
        guard(load)();
    }

    more.addEventListener("click", guard(load));
    const el = h(
        "div",
        { class: "list page matches-page" },
        h("h1", { class: "page-title" }, "Matches"),
        h("p", { class: "muted lede" }, "Albums that MusicBrainz knows with high confidence. Accept the ones that look right and they are staged as one changeset to review."),
        header,
        fieldBar,
        h(
            "table",
            { class: "grid" },
            h(
                "colgroup",
                {},
                h("col", { style: "width:28px" }),
                h("col", { style: "width:26%" }),
                h("col"),
                h("col", { style: "width:90px" }),
                h("col", { style: "width:56px" }),
                h("col", { style: "width:56px" }),
                h("col", { style: "width:60px" }),
            ),
            h("thead", {}, h("tr", {}, ...["", "Your album", "MusicBrainz release", "Date", "Tracks", "Fit", ""].map((t, i) => h("th", { class: i === 4 || i === 5 ? "num" : "" }, t)))),
            body,
        ),
        h("div", { class: "foot" }, more),
    );
    reset();
    return { el, reload: reset, destroy() {} };
}
