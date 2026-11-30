// Pure helpers (no DOM), unit-tested with `node --test "web/test/*.test.js"`.

import { dateLabel, prefs } from "./prefs.js";

export const FIELDS = [
    { key: "title", label: "Title" },
    { key: "artists", label: "Artists", list: true },
    { key: "album", label: "Album" },
    { key: "album_artists", label: "Album artist", list: true },
    { key: "genres", label: "Genres", list: true },
    { key: "composers", label: "Composers", list: true },
    { key: "comment", label: "Comment" },
    { key: "compilation", label: "Compilation", bool: true },
    { key: "track_number", label: "Track #", int: true },
    { key: "track_total", label: "Track total", int: true },
    { key: "disc_number", label: "Disc #", int: true },
    { key: "disc_total", label: "Disc total", int: true },
    {
        key: "date",
        get label() {
            return dateLabel();
        },
        get hint() {
            return prefs.id3 === "2.3" ? "A year" : "A year, or a full date as YYYY-MM-DD";
        },
    },
    { key: "musicbrainz_recordingid", label: "MB recording" },
    { key: "musicbrainz_albumid", label: "MB release" },
];

const LIST_SEP = ";";

export function formatValue(field, value) {
    if (value == null) return "";
    if (field.bool) return value ? "yes" : "";
    if (field.key === "date" && prefs.id3 === "2.3" && /^\d{4}\b/.test(String(value))) return String(value).slice(0, 4); // with ID3v2.3 the year only; a full date in the file is left alone until the field is edited
    return field.list ? value.join(`${LIST_SEP} `) : String(value);
}

export function parseValue(field, text) {
    if (field.bool) return /^(1|true|yes|y)$/i.test(text.trim());
    const t = text.trim();
    if (field.list)
        return t
            .split(LIST_SEP)
            .map((s) => s.trim())
            .filter(Boolean);
    return t;
}

/** The value shared by all tracks for a field: {same, value} (value is "" when mixed/empty). */
export function commonValue(tracks, field) {
    const shown = tracks.map((t) => formatValue(field, t.tags[field.key]));
    const first = shown[0] ?? "";
    const same = shown.every((s) => s === first);
    return { same, value: same ? first : "" };
}

/**
 * Build changeset patches. `edits` maps field key -> {text} or {clear: true}; untouched
 * fields are absent. An empty text also means "remove the tag".
 */
export function buildPatches(tracks, edits) {
    const set = {};
    const clear = [];
    for (const field of FIELDS) {
        const edit = edits[field.key];
        if (!edit) continue;
        const value = edit.clear ? "" : edit.text;
        if (value.trim() === "") clear.push(field.key);
        else set[field.key] = parseValue(field, value);
    }
    // The cover is an image id from /api/artwork (not free text), or a removal.
    if (edits.cover?.clear) clear.push("cover");
    else if (edits.cover?.sha) set.cover = edits.cover.sha;
    return tracks.map((t) => ({
        path: t.path,
        set: { ...set },
        clear: [...clear],
    }));
}

/** Indexes between two rows, inclusive, whichever order. */
export function rangeBetween(a, b) {
    const [lo, hi] = a <= b ? [a, b] : [b, a];
    return Array.from({ length: hi - lo + 1 }, (_, i) => lo + i);
}

export const baseName = (path) => path.slice(path.lastIndexOf("/") + 1);
export const dirName = (path) => path.slice(0, Math.max(0, path.lastIndexOf("/")));
export const extension = (path) => {
    const name = baseName(path);
    const i = name.lastIndexOf(".");
    return i > 0 ? name.slice(i + 1).toLowerCase() : "";
};

/** Duration as m:ss (h:mm:ss from an hour up); "" when unknown. */
export function formatLength(seconds) {
    if (!seconds) return "";
    const total = Math.round(seconds);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = String(total % 60).padStart(2, "0");
    return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

/** Local date (YYYY-MM-DD) of a nanosecond epoch timestamp; "" when unknown. */
export function formatAdded(ns) {
    if (!ns) return "";
    const d = new Date(ns / 1e6);
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** File name of a track (the last path segment). */
export function filename(t) {
    return t.path.split("/").pop();
}

/** Folders leading to a track's file ("" for a file at the root). */
export function folder(t) {
    const i = t.path.lastIndexOf("/");
    return i < 0 ? "" : t.path.slice(0, i);
}

export function trackLabel(t) {
    const n = t.track_number ? `${t.disc_number ? `${t.disc_number}-` : ""}${t.track_number}` : "";
    return n;
}

export function describeValue(v) {
    if (v == null) return "∅";
    return Array.isArray(v) ? v.join("; ") : String(v);
}

/** Split text so a CSS ellipsis can fall in the middle: [head that may shrink, tail that always shows]. */
export function splitMiddle(text, tail = 12) {
    if (text.length <= tail * 2) return [text, ""];
    return [text.slice(0, -tail), text.slice(-tail)];
}

/** Where a path's directory is shortened: keep its last folder visible. */
export function splitPathMiddle(dir) {
    const last = dir.lastIndexOf("/");
    return splitMiddle(dir, Math.min(Math.max(dir.length - last, 12), 28));
}

/**
 * The folder tree for the directory browser. Each node: { name, path, own, count, children }, where
 * `own` counts tracks directly inside and `count` includes everything below. Library roots are the
 * top nodes; a folder outside every root becomes a top node of its own.
 */
export function buildTree(roots, folders) {
    const label = (p) => p.split("/").filter(Boolean).pop() || p;
    const top = new Map();
    const node = (name, path) => ({ name, path, own: 0, count: 0, children: [] });
    const rootOf = (path) => roots.filter((r) => path === r || path.startsWith(r.replace(/\/$/, "") + "/")).sort((a, b) => b.length - a.length)[0];
    for (const r of roots) top.set(r, node(label(r), r));
    for (const { path, tracks } of folders) {
        const root = rootOf(path) ?? path;
        if (!top.has(root)) top.set(root, node(label(root), root));
        let cur = top.get(root);
        cur.count += tracks;
        const rest = path === root ? [] : path.slice(root.replace(/\/$/, "").length + 1).split("/");
        let at = root.replace(/\/$/, "");
        for (const part of rest) {
            at += "/" + part;
            let child = cur.children.find((c) => c.name === part);
            if (!child) cur.children.push((child = node(part, at)));
            child.count += tracks;
            cur = child;
        }
        cur.own += tracks;
    }
    const sort = (n) => {
        n.children.sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: "base", numeric: true }));
        n.children.forEach(sort);
    };
    const out = [...top.values()];
    out.forEach(sort);
    return out;
}

/** Paths from the top down to `path`'s parent: the folders to open to reveal it. */
export function ancestors(path) {
    const parts = path.split("/");
    return parts.slice(1, -1).map((_, i) => parts.slice(0, i + 2).join("/"));
}

/** The Changes pages group changesets by status; a partly applied one counts as applied. */
export const CHANGE_BUCKETS = { staged: ["staged"], applied: ["applied", "partial"], undone: ["undone"] };

export function bucketOf(status) {
    return Object.keys(CHANGE_BUCKETS).find((b) => CHANGE_BUCKETS[b].includes(status)) ?? "staged";
}

/**
 * Whether the selected tracks can be matched on MusicBrainz as one album: they must all belong
 * to the same, named album. Returns `{ key }` to match, or `{ reason }` saying why not.
 */
export function matchTarget(tracks) {
    if (!tracks.length) return { reason: "Select tracks first" };
    const keys = new Set(tracks.map((t) => t.album_key));
    if (keys.size > 1) return { reason: "The selected tracks belong to different albums. Select tracks from one album to match it." };
    if (!tracks[0].album) return { reason: "These tracks have no album title to match on." };
    return { key: tracks[0].album_key };
}
