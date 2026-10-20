import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { session } from "./session.js";

export const FIELD_LABELS = {
    ids: "MusicBrainz IDs",
    title: "Track titles",
    artists: "Track artists",
    album: "Album title",
    album_artists: "Album artist",
    date: "Release date",
    numbers: "Track / disc numbers and totals",
};

/** Match an album to a MusicBrainz release and stage the chosen differences. */
export function matchView(albumKey, { toast }) {
    const el = h("div", { class: "list pad" });
    let selected = null;
    const chosen = new Set();

    const say = (text, cls = "muted") => el.replaceChildren(h("div", { class: cls }, text));

    const artistInput = h("input", {
        placeholder: "Artist",
        spellcheck: "false",
    });
    const albumInput = h("input", { placeholder: "Album", spellcheck: "false" });
    const yearInput = h("input", {
        placeholder: "Year",
        size: 4,
        maxlength: 4,
        style: "width:56px",
        title: "Releases from this year are listed first",
    });
    const searchBox = h("form", { class: "inline" }, h("strong", {}, "Search MusicBrainz for"), artistInput, albumInput, yearInput, h("button", { type: "submit" }, "Search"));
    const results = h("div");
    let status = null;

    async function search() {
        results.replaceChildren(h("div", { class: "muted" }, "Searching MusicBrainz…"));
        try {
            const found = await api(`/enrich/candidates${qs({ album_key: albumKey, artist: artistInput.value, album: albumInput.value, year: yearInput.value })}`);
            render(status, found);
        } catch (err) {
            results.replaceChildren(h("div", { class: "err" }, err.message));
        }
    }
    searchBox.addEventListener("submit", (e) => {
        e.preventDefault();
        search();
    });

    async function load() {
        say("Loading…");
        try {
            status = await api("/enrich/status");
            if (!status.configured) return say(status.message, "err");
            status.default_fields.forEach((f) => chosen.add(f));
            const guess = await api(`/enrich/guess${qs({ album_key: albumKey })}`);
            artistInput.value = guess.artist;
            albumInput.value = guess.album;
            yearInput.value = guess.year;
            el.replaceChildren(searchBox, results);
            await search();
        } catch (err) {
            say(err.message, "err");
        }
    }

    function render(status, found) {
        if (!found.length)
            return results.replaceChildren(
                h("div", { class: "muted" }, "MusicBrainz has no release for that artist and album. Change the search above (try just the album title, or leave the artist empty)."),
            );
        const stageButton = h("button", { class: "primary", disabled: true }, "Stage changes");
        const refresh = () => {
            stageButton.disabled = !selected || chosen.size === 0 || !session.canWrite;
        };

        const rows = found.map((c) => {
            const tr = h(
                "tr",
                { class: "clickable" },
                h("td", {}, h("input", { type: "radio", name: "release" })),
                h(
                    "td",
                    { class: "wrap" },
                    h(
                        "a",
                        {
                            href: `https://musicbrainz.org/release/${c.id}`,
                            target: "_blank",
                            rel: "noopener",
                        },
                        c.title,
                    ),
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
                        ? h(
                              "span",
                              {
                                  class: c.matched === c.total ? "s-applied" : c.matched ? "s-partial" : "s-conflict",
                              },
                              `${c.matched}/${c.total} tracks`,
                          )
                        : h("span", { class: "muted" }, "not checked"),
                ),
            );
            tr.addEventListener("click", (e) => {
                if (e.target.tagName === "A") return;
                selected = c;
                rows.forEach((r) => r.classList.toggle("sel", r === tr));
                tr.querySelector("input").checked = true;
                refresh();
            });
            return tr;
        });

        const boxes = status.fields.map((f) =>
            h(
                "label",
                { class: "check" },
                h("input", {
                    type: "checkbox",
                    checked: chosen.has(f),
                    onchange: (e) => {
                        e.target.checked ? chosen.add(f) : chosen.delete(f);
                        refresh();
                    },
                }),
                ` ${FIELD_LABELS[f] ?? f}`,
            ),
        );

        stageButton.addEventListener("click", async () => {
            stageButton.disabled = true;
            try {
                const out = await api("/enrich/stage", {
                    method: "POST",
                    body: {
                        album_key: albumKey,
                        release_id: selected.id,
                        fields: [...chosen],
                    },
                });
                toast(`Staged ${out.matched} matched tracks${out.unmatched ? ` and ${out.unmatched} unmatched ones (album-level tags only)` : ""}`);
                location.hash = `#/staged?id=${out.changeset.id}`;
            } catch (err) {
                toast(err.message, true);
                refresh();
            }
        });

        results.replaceChildren(
            h("h3", {}, "Releases on MusicBrainz"),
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
            h("h3", {}, "Take from the release"),
            h("div", { class: "checks" }, ...boxes),
            h("div", { class: "row" }, stageButton, h("span", { class: "muted" }, "Nothing is written until you apply the changeset.")),
        );
        refresh();
    }

    load();
    return { el, reload: load, destroy() {} };
}
