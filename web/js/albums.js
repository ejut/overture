import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { openMatch } from "./match.js";
import { session } from "./session.js";
import { filterBar, filterQuery, isFiltered } from "./filterbar.js";
import { grid } from "./grid.js";
import { loadRoots, relativePath } from "./roots.js";

export function albumsView(toast, artistKey = null) {
    const g = grid({
        rowHeight: 40,
        empty: isFiltered() ? "No albums match the filter." : "No albums yet.",
        onError: (err) => toast(err.message, true),
        fetch: async (cursor) => {
            const page = await api(`/albums${qs({ cursor, limit: 200, artist_key: artistKey, ...filterQuery() })}`);
            return { items: page.items, next: page.next_cursor };
        },
        onRow: (album) => {
            location.hash = `#/album/${encodeURIComponent(album.album_key)}`;
        },
        columns: [
            {
                label: "",
                width: "44px",
                cell: (a) =>
                    a.cover
                        ? h("img", {
                              class: "thumb",
                              loading: "lazy",
                              alt: "",
                              src: `/api/albums/art${qs({ album_key: a.album_key, size: 64 })}`,
                          })
                        : "",
            },
            { label: "Album", width: "34%", cell: (a) => a.album || "(no album)" },
            { label: "Album artist", width: "26%", cell: (a) => a.album_artist },
            {
                label: "Tracks",
                width: "56px",
                cls: "num",
                cell: (a) => a.track_count,
            },
            { label: "Folder", cls: "muted", cell: (a) => relativePath(a.folder) },
            {
                label: "",
                width: "70px",
                cell: (a) =>
                    session.canWrite
                        ? h(
                              "button",
                              {
                                  onclick: (e) => {
                                      e.stopPropagation();
                                      openMatch(a.album_key, { toast });
                                  },
                              },
                              "Match",
                          )
                        : "",
            },
        ],
    });
    loadRoots().then(() => g.reload());
    const info = h("div", { class: "chips muted artist-info" }, artistKey ? "Loading artist information…" : null);
    if (artistKey) loadArtistInfo(artistKey, info);
    const chip = artistKey
        ? h(
              "div",
              { class: "chips" },
              h(
                  "button",
                  {
                      title: "Show all albums",
                      onclick: () => (location.hash = "#/albums"),
                  },
                  "Clear filter ✕",
              ),
              h("button", { onclick: () => (location.hash = "#/artists") }, "← Artists"),
          )
        : null;
    const bar = filterBar({ title: "Albums", onFind: () => g.reload() });
    return {
        el: h("div", { class: "pane" }, bar.el, chip, chip ? info : null, g.el),
        reload: () => g.reload(),
        destroy: () => {
            bar.destroy();
            g.destroy();
        },
    };
}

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

/** One line from MusicBrainz about the artist (best effort: silent if it is not configured). */
async function loadArtistInfo(artistKey, box) {
    try {
        const a = await api(`/enrich/artist${qs({ artist_key: artistKey })}`);
        if (!a.found) return box.replaceChildren(`${a.name}: not found on MusicBrainz`);
        const years = a.begin ? `${a.begin}–${a.ended ? (a.end ?? "") : "present"}` : "";
        const facts = [a.type, a.area ?? a.country, years, a.disambiguation, a.genres.slice(0, 4).join(", ")].filter(Boolean);
        box.replaceChildren(
            h("strong", {}, a.name),
            facts.length ? ` — ${facts.join(" · ")} ` : " ",
            ...Object.entries(a.links).flatMap(([kind, url]) => [h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, LINK_LABELS[kind] ?? kind), " "]),
            h(
                "a",
                {
                    href: `https://musicbrainz.org/artist/${a.id}`,
                    target: "_blank",
                    rel: "noopener noreferrer",
                },
                "MusicBrainz",
            ),
        );
    } catch {
        box.replaceChildren(); // not configured or offline: the albums are what matters
    }
}
