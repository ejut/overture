import { api } from "./api.js";
import { h } from "./dom.js";

const MISSING_LABELS = {
    title: "title",
    artists: "artist",
    album: "album",
    album_artists: "album artist",
    genres: "genre",
    date: "date",
    cover: "cover art",
    musicbrainz_albumid: "MusicBrainz release id",
};

const fmtBytes = (n) => {
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    while (n >= 1024 && i < units.length - 1) {
        n /= 1024;
        i++;
    }
    return `${n.toFixed(i ? 1 : 0)} ${units[i]}`;
};

/** A horizontal bar chart as plain rows: label, bar, value. */
function bars(rows, { label, value, text = (r) => String(value(r)), href }) {
    const max = Math.max(1, ...rows.map(value));
    return h(
        "table",
        { class: "grid bars" },
        h("colgroup", {}, h("col", { style: "width:120px" }), h("col"), h("col", { style: "width:90px" })),
        h(
            "tbody",
            {},
            ...rows.map((r) =>
                h(
                    "tr",
                    {},
                    h("td", {}, href ? h("a", { href: href(r) }, label(r)) : label(r)),
                    h(
                        "td",
                        {},
                        h("div", {
                            class: "bar-fill",
                            style: `width:${(100 * value(r)) / max}%`,
                        }),
                    ),
                    h("td", { class: "num" }, text(r)),
                ),
            ),
        ),
    );
}

export function overviewView({ toast }) {
    const el = h("div", { class: "list page overview" }, h("div", { class: "muted" }, "Loading…"));

    async function load() {
        try {
            const s = await api("/stats");
            const card = (value, label) => h("div", { class: "stat" }, h("div", { class: "stat-value" }, value), h("div", { class: "muted" }, label));
            const missing = Object.entries(s.missing)
                .filter(([, n]) => n > 0)
                .map(([k, n]) => ({ k, n }));
            el.replaceChildren(
                h("h1", { class: "page-title" }, "Overview"),
                h("p", { class: "muted lede" }, "What is in your library right now."),
                h(
                    "div",
                    { class: "cards" },
                    card(s.tracks.toLocaleString(), "tracks"),
                    card(s.albums.toLocaleString(), "albums"),
                    card(s.artists.toLocaleString(), "artists"),
                    card(fmtBytes(s.bytes), "on disk"),
                ),
                h(
                    "div",
                    { class: "cols" },
                    h(
                        "section",
                        { class: "panel" },
                        h("h3", {}, "Formats"),
                        bars(s.formats, {
                            label: (r) => r.format,
                            value: (r) => r.tracks,
                            text: (r) => `${r.tracks.toLocaleString()} · ${fmtBytes(r.bytes)}`,
                        }),
                    ),
                    h(
                        "section",
                        { class: "panel" },
                        h("h3", {}, "Decades"),
                        s.decades.length
                            ? bars(s.decades, {
                                  label: (r) => r.decade,
                                  value: (r) => r.tracks,
                                  text: (r) => r.tracks.toLocaleString(),
                              })
                            : h("div", { class: "muted" }, "No dates."),
                    ),
                    h(
                        "section",
                        { class: "panel" },
                        h("h3", {}, "Top genres"),
                        s.genres.length
                            ? bars(s.genres, {
                                  label: (r) => r.genre,
                                  value: (r) => r.tracks,
                                  text: (r) => r.tracks.toLocaleString(),
                              })
                            : h("div", { class: "muted" }, "No genres."),
                    ),
                    h(
                        "section",
                        { class: "panel" },
                        h("h3", {}, "Tracks without…"),
                        missing.length
                            ? bars(missing, {
                                  label: (r) => MISSING_LABELS[r.k] ?? r.k,
                                  value: (r) => r.n,
                                  text: (r) => r.n.toLocaleString(),
                                  href: () => "#/audit",
                              })
                            : h("div", { class: "s-applied" }, "Nothing missing. Nice."),
                    ),
                ),
            );
        } catch (err) {
            toast(err.message, true);
        }
    }
    load();
    return { el, reload: load, destroy() {} };
}
