import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { editorToggleButton } from "./editortoggle.js";
import { openMatch } from "./match.js";
import { formatLength, rangeBetween, trackLabel } from "./logic.js";
import { session } from "./session.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const MAX_TRACKS = 2000;

const fmtBytes = (n) => {
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    while (n >= 1024 && i < units.length - 1) {
        n /= 1024;
        i++;
    }
    return `${n.toFixed(i ? 1 : 0)} ${units[i]}`;
};

/** A longer duration as "1 h 12 min", shorter ones as "42 min" (the list uses m:ss). */
const fmtTotal = (seconds) => {
    if (seconds < 60) return `${Math.round(seconds)} s`;
    const minutes = Math.round(seconds / 60);
    return minutes >= 60 ? `${Math.floor(minutes / 60)} h ${minutes % 60} min` : `${minutes} min`;
};

const releaseLink = (id) => (UUID.test(id) ? h("a", { href: `https://musicbrainz.org/release/${id}`, target: "_blank", rel: "noopener noreferrer" }, id) : id);

/**
 * One album: cover, totals, its MusicBrainz state, open audit findings and the track list. Tracks
 * are selected right here (click, Shift for a range, Ctrl/⌘ to add) and edited in the side panel.
 */
export function albumView(albumKey, { toast, selection }) {
    const el = h("div", { class: "list album" });
    let tracks = []; // this album's rows, in track order
    let anchor = null;
    const rows = new Map(); // track id -> <tr>
    const paintSelection = () =>
        rows.forEach((tr, id) =>
            tr.classList.toggle(
                "sel",
                selection.tracks.some((t) => t.id === id),
            ),
        );
    const off = selection.on(paintSelection);

    function pick(index, e) {
        const track = tracks[index];
        if (e.shiftKey && anchor != null) selection.replace(rangeBetween(anchor, index).map((i) => tracks[i]));
        else if (e.metaKey || e.ctrlKey) selection.toggle(track);
        else selection.replace([track]);
        anchor = index;
    }

    const section = (title, ...body) => h("section", { class: "panel" }, h("h3", {}, title), ...body);
    const kv = (rows) => h("table", { class: "kv" }, ...rows.filter(Boolean).map(([k, v]) => h("tr", {}, h("th", {}, k), h("td", {}, v))));

    async function allTracks() {
        const items = [];
        let cursor = null;
        do {
            const page = await api(`/tracks${qs({ album_key: albumKey, sort: "track", limit: 200, cursor })}`);
            items.push(...page.items);
            cursor = page.next_cursor;
        } while (cursor && items.length < MAX_TRACKS);
        return items;
    }

    function matchSection(a) {
        const rows = [];
        if (a.release_ids.length) {
            rows.push(["Release", h("span", {}, ...a.release_ids.flatMap((id, i) => (i ? [", ", releaseLink(id)] : [releaseLink(id)])))]);
            if (a.tracks_without_release_id) rows.push(["Missing id", `${a.tracks_without_release_id} of ${a.track_count} tracks have no release id`]);
        } else {
            rows.push(["Release", h("span", { class: "muted" }, "none of the tracks is tagged with a MusicBrainz release")]);
        }
        const s = a.suggestion;
        if (s && s.status === "open") {
            rows.push([
                "Suggested match",
                h(
                    "span",
                    {},
                    `${s.release_title} by ${s.release_artists.join(", ")}${s.release_date ? ` (${s.release_date})` : ""}, ${Math.round(Math.min(s.fit, 1) * 100)}% fit `,
                    h("a", { href: "#/suggestions" }, "review"),
                ),
            ]);
        }
        return section("MusicBrainz", kv(rows));
    }

    function findingsSection(a) {
        if (!a.findings.length) return section("Problems", h("span", { class: "muted" }, "No open audit findings for this album. (Run the audit from the Audit tab to refresh.)"));
        // The same problem is often reported once per track: show it once, with a count.
        const groups = new Map();
        for (const f of a.findings) {
            const key = `${f.check}\u0000${f.severity}\u0000${f.message}`;
            groups.set(key, { ...f, count: (groups.get(key)?.count ?? 0) + 1 });
        }
        return section(
            "Problems",
            h(
                "table",
                { class: "kv" },
                ...[...groups.values()].map((f) =>
                    h(
                        "tr",
                        {},
                        h("th", {}, h("span", { class: f.severity === "error" ? "s-failed" : "" }, f.severity)),
                        h("td", {}, f.message, f.count > 1 ? ` (${f.count} tracks)` : "", " ", h("a", { href: `#/audit/${encodeURIComponent(f.check)}` }, f.check)),
                    ),
                ),
            ),
        );
    }

    function trackTable(a) {
        const showArtist = tracks.some((t) => t.artist !== a.album_artist);
        return h(
            "section",
            { class: "album-tracks" },
            h(
                "table",
                { class: "grid plain" },
                h(
                    "thead",
                    {},
                    h("tr", {}, h("th", { class: "num" }, "Track"), h("th", {}, "Title"), showArtist ? h("th", {}, "Artist") : null, h("th", { class: "num" }, "Length"), h("th", {}, "File")),
                ),
                h(
                    "tbody",
                    {},
                    ...tracks.map((t, i) => {
                        const tr = h(
                            "tr",
                            { class: "clickable", title: "Select to edit (Shift: range, Ctrl/⌘: add)", onclick: (e) => pick(i, e) },
                            h("td", { class: "num" }, trackLabel(t)),
                            h("td", {}, t.title || "(no title)"),
                            showArtist ? h("td", {}, t.artist) : null,
                            h("td", { class: "num" }, formatLength(t.length_s)),
                            h("td", { class: "muted" }, t.path.split("/").pop()),
                        );
                        rows.set(t.id, tr);
                        return tr;
                    }),
                ),
            ),
        );
    }

    async function load({ first = false } = {}) {
        const scroll = el.scrollTop;
        try {
            const [a, fresh] = await Promise.all([api(`/album${qs({ album_key: albumKey })}`), allTracks()]);
            tracks = fresh;
            rows.clear();
            const cover = a.cover ? h("img", { class: "cover-img big", alt: "", src: `/api/albums/art${qs({ album_key: a.album_key, size: 256 })}` }) : h("div", { class: "cover-img big none" }, "♪");
            const facts = [`${a.track_count} track${a.track_count === 1 ? "" : "s"}`, a.total_length_s ? fmtTotal(a.total_length_s) : null, a.years.join(", ") || null, fmtBytes(a.total_size)]
                .filter(Boolean)
                .join(" · ");
            el.replaceChildren(
                h("a", { class: "crumb", href: "#/albums" }, "‹ Albums"),
                h(
                    "div",
                    { class: "album-hero" },
                    cover,
                    h(
                        "div",
                        { class: "album-meta" },
                        h("div", { class: "eyebrow" }, "Album"),
                        h("h1", { class: "album-title" }, a.album || "(no album)"),
                        h("a", { class: "album-artist", href: `#/albums?artist=${encodeURIComponent(a.artist_key)}` }, a.album_artist || "(no artist)"),
                        h("div", { class: "muted" }, facts),
                        h(
                            "div",
                            { class: "row album-actions" },
                            session.canWrite
                                ? h("button", { class: "primary", title: "Select every track to edit them together", onclick: () => selection.replace(tracks) }, "Select all tracks")
                                : null,
                            session.canWrite ? h("button", { onclick: () => openMatch(a.album_key, { toast }) }, "Match on MusicBrainz…") : null,
                            editorToggleButton(),
                        ),
                    ),
                ),
                trackTable(a),
                h(
                    "div",
                    { class: "panels album-info" },
                    section(
                        "Details",
                        kv([
                            a.genres.length ? ["Genre", a.genres.join("; ")] : null,
                            [
                                "Format",
                                Object.entries(a.formats)
                                    .map(([ext, n]) => `${ext} × ${n}`)
                                    .join(", "),
                            ],
                            a.disc_count > 1 ? ["Discs", a.disc_count] : null,
                            ["Folder", h("span", {}, ...a.folders.flatMap((f, i) => (i ? [h("br"), f] : [f])))],
                            a.tracks_without_length && a.tracks_without_length < a.track_count ? ["Length", `${a.tracks_without_length} tracks have no length yet (run a full rescan)`] : null,
                        ]),
                    ),
                    matchSection(a),
                    findingsSection(a),
                ),
            );
            el.scrollTop = scroll;
            if (first && session.canWrite) selection.replace(tracks); // the editor opens on the whole album
            paintSelection();
        } catch (err) {
            toast(err.message, true);
            el.replaceChildren(h("div", { class: "empty" }, err.message), h("button", { onclick: () => (location.hash = "#/albums") }, "← Albums"));
        }
    }

    load({ first: true });
    return {
        el,
        reload: load,
        selectAll: () => selection.replace(tracks), // Cmd/Ctrl+A on the album page (Esc, handled globally, clears it)
        // Edits were written to the files: follow the album if its identity changed, else redraw.
        repaint() {
            const moved = tracks.filter((t) => t.album_key !== albumKey);
            const keys = new Set(moved.map((t) => t.album_key));
            if (moved.length === tracks.length && keys.size === 1) location.hash = `#/album/${encodeURIComponent([...keys][0])}`;
            else load();
        },
        destroy: off,
    };
}
