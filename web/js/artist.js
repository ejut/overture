import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { filterBar, filterQuery, isFiltered } from "./filterbar.js";
import { tracksView } from "./tracks.js";

const MAX_ALBUMS = 500;

const LINK_LABELS = {
    "official homepage": "Website",
    wikipedia: "Wikipedia",
    wikidata: "Wikidata",
    discogs: "Discogs",
    bandcamp: "Bandcamp",
    allmusic: "AllMusic",
    "last.fm": "Last.fm",
    "social network": "Social",
    streaming: "Streaming",
};

/** What MusicBrainz says about the artist (best effort: silent if it is not configured or offline). */
async function loadArtistInfo(artistKey, facts, links, setName) {
    try {
        const a = await api(`/enrich/artist${qs({ artist_key: artistKey })}`);
        if (!a.found) return (facts.textContent = "Not found on MusicBrainz");
        setName(a.name);
        const years = a.begin ? `${a.begin}–${a.ended ? (a.end ?? "") : "present"}` : "";
        facts.textContent = [a.type, a.area ?? a.country, years, a.disambiguation, a.genres.slice(0, 4).join(", ")].filter(Boolean).join(" · ");
        const link = (href, text) => h("a", { class: "chip-link", href, target: "_blank", rel: "noopener noreferrer" }, text);
        links.replaceChildren(...Object.entries(a.links).map(([kind, url]) => link(url, LINK_LABELS[kind] ?? kind)), link(`https://musicbrainz.org/artist/${a.id}`, "MusicBrainz"));
    } catch {
        facts.textContent = ""; // the albums are what matters
    }
}

/** One artist: a hero with what MusicBrainz knows, their albums as covers, then all their songs (selectable, for the edit panel). */
export function artistView(toast, artistKey, selection) {
    const name = h("h1", { class: "album-title" }, "…");
    const stats = h("div", { class: "muted" });
    const facts = h("div", { class: "artist-facts muted" }, "Loading artist information…");
    const links = h("div", { class: "artist-links" });
    const tiles = h("div", { class: "tiles" });
    // the bar reads "Artists – Name", like the album page
    const trail = (text) => h("span", { class: "bar-trail" }, h("a", { href: "#/artists" }, "Artists"), text ? ` – ${text}` : "");
    const setName = (text) => {
        name.textContent = text;
        bar.setTitle(trail(text));
    };

    const albumCount = h("span", { class: "muted" });
    const songCount = h("span", { class: "muted" });
    let songs = null;
    function songTable() {
        songs?.destroy();
        songs = tracksView({ artistKey, layoutKey: "artist", route: "albums", exclude: ["path", "filename"], covers: false, sort: "path" }, selection, toast);
        return songs.el;
    }
    const songsBox = h("section", { class: "album-tracks artist-songs" });

    async function load() {
        songsBox.replaceChildren(songTable());
        try {
            const items = [];
            let cursor = null;
            do {
                const page = await api(`/albums${qs({ cursor, limit: 200, artist_key: artistKey, ...filterQuery() })}`);
                items.push(...page.items);
                cursor = page.next_cursor;
            } while (cursor && items.length < MAX_ALBUMS);
            if (!name.dataset.named) setName(items[0]?.album_artist || artistKey);
            const tracks = items.reduce((n, a) => n + a.track_count, 0);
            stats.textContent = `${items.length} album${items.length === 1 ? "" : "s"} · ${tracks} track${tracks === 1 ? "" : "s"}`;
            albumCount.textContent = items.length.toLocaleString();
            songCount.textContent = tracks.toLocaleString();
            tiles.replaceChildren(
                ...(items.length
                    ? items.map((a) =>
                          h(
                              "a",
                              { class: "tile", href: `#/album/${encodeURIComponent(a.album_key)}`, title: a.album },
                              a.cover
                                  ? h("img", { class: "tile-cover", loading: "lazy", alt: "", src: `/api/albums/art${qs({ album_key: a.album_key, size: 256 })}` })
                                  : h("div", { class: "tile-cover none" }, "♪"),
                              h("div", { class: "tile-title" }, a.album || "(no album)"),
                              h("div", { class: "tile-sub muted" }, `${a.track_count} track${a.track_count === 1 ? "" : "s"}`),
                          ),
                      )
                    : [h("div", { class: "empty" }, isFiltered() ? "No albums match the filter." : "No albums yet.")]),
            );
        } catch (err) {
            toast(err.message, true);
        }
    }

    const bar = filterBar({ title: trail(""), onFind: load, editor: true });
    const named = (text) => {
        name.dataset.named = "1";
        setName(text);
    };
    loadArtistInfo(artistKey, facts, links, named);
    load();
    const page = h(
        "div",
        { class: "list album artist-page" },
        h("div", { class: "album-hero" }, h("div", { class: "album-meta" }, h("div", { class: "eyebrow" }, "Artist"), name, stats, facts, links)),
        h("h2", { class: "section-divider" }, "Albums", albumCount),
        tiles,
        h("h2", { class: "section-divider" }, "Songs", songCount),
        songsBox,
    );
    return {
        el: h("div", { class: "pane" }, bar.el, page),
        reload: load,
        repaint: () => songs?.repaint(),
        selectAll: () => songs?.selectAll(),
        destroy: () => {
            songs?.destroy();
            bar.destroy();
        },
    };
}
