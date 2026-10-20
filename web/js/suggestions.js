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
    const header = h("div", { class: "bar" });
    const body = h("tbody");
    const more = h("button", { style: "display:none" }, "Load more");
    const chosen = new Set();
    const fields = new Set(savedFields());
    const fieldBar = h("div", { class: "bar" });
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
        const open = counts.open ?? 0;
        header.replaceChildren(
            ...[
                h("strong", {}, "MusicBrainz suggestions"),
                h("span", { class: "muted" }, `${open} open · ${counts.accepted ?? 0} accepted · ${counts.rejected ?? 0} rejected`),
                h("span", { class: "spacer" }),
                h(
                    "select",
                    {
                        onchange: (e) => {
                            status = e.target.value;
                            reset();
                        },
                    },
                    ...["open", "rejected", "accepted"].map((s) => h("option", { value: s, selected: s === status }, s)),
                ),
                session.canWrite
                    ? [
                          h(
                              "button",
                              {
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
            h("span", { class: "muted" }, "When accepting, take:"),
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
            h("td", { class: "wrap" }, h("div", {}, s.album), h("div", { class: "muted" }, s.album_key.split("|")[0])),
            h(
                "td",
                { class: "wrap" },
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
            h("td", {}, s.release_date ?? ""),
            h("td", { class: "num" }, s.track_count),
            h("td", { class: "num" }, `${Math.round(Math.min(s.fit, 1) * 100)}%`),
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
        { class: "list" },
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
