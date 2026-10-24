import { api, qs } from "./api.js";
import { copyText } from "./contextmenu.js";
import { openEditDialog } from "./editdialog.js";
import { openIdentify } from "./identify.js";
import { openMatch } from "./match.js";
import { session } from "./session.js";

const MAX_SELECT = 20000;
const go = (hash) => () => (location.hash = hash);
const musicBrainz = (path) => () => window.open(`https://musicbrainz.org/${path}`, "_blank", "noopener");

/** Add every track matching `params` (album_key, artist_key, folder…) to the selection, a page at a time. */
export async function selectTracks(params, selection, toast, what) {
    const found = [];
    let cursor = null;
    try {
        do {
            const page = await api(`/tracks${qs({ ...params, cursor, limit: 500 })}`);
            found.push(...page.items);
            cursor = page.next_cursor;
        } while (cursor && found.length < MAX_SELECT);
    } catch (err) {
        return toast(err.message, true);
    }
    selection.replace(found.slice(0, MAX_SELECT));
    toast(`Selected ${found.length.toLocaleString()} song${found.length === 1 ? "" : "s"}${what ? ` from ${what}` : ""}`);
}

const copy = (toast, text, what) => async () => {
    const ok = await copyText(text);
    toast(ok ? `Copied the ${what}` : "Could not copy to the clipboard", !ok);
};

/** Right-click menu of a song: where it lives, selecting around it, MusicBrainz, copying. */
export function trackMenu(track, { selection, toast, selectAll }) {
    const many = selection.size > 1 && selection.has(track);
    const mbRelease = track.tags?.musicbrainz_albumid;
    const mbRecording = track.tags?.musicbrainz_recordingid;
    const title = track.title || track.path.split("/").pop();
    return [
        many ? { heading: `${selection.size.toLocaleString()} songs selected` } : null,
        session.canWrite ? { label: many ? `Edit ${selection.size.toLocaleString()} songs…` : "Edit…", hint: "E", onclick: () => openEditDialog(many ? selection.tracks : [track], { toast }) } : null,
        "-",
        track.album_key ? { label: "Go to album", onclick: go(`#/album/${encodeURIComponent(track.album_key)}`) } : null,
        track.artist_key ? { label: "Go to artist", onclick: go(`#/albums?artist=${encodeURIComponent(track.artist_key)}`) } : null,
        { label: "Show in Directories", onclick: go(`#/directories?path=${encodeURIComponent(track.path.split("/").slice(0, -1).join("/"))}`) },
        "-",
        track.album_key ? { label: "Select album", hint: track.album || "", onclick: () => selectTracks({ album_key: track.album_key }, selection, toast, track.album || "this album") } : null,
        track.artist_key ? { label: "Select artist", hint: track.artist || "", onclick: () => selectTracks({ artist_key: track.artist_key }, selection, toast, track.artist || "this artist") } : null,
        { label: "Select folder", onclick: () => selectTracks({ folder: track.path.split("/").slice(0, -1).join("/") }, selection, toast, "this folder") },
        selectAll ? { label: "Select all in list", hint: "⌘A", onclick: selectAll } : null,
        many ? { label: "Remove from selection", onclick: () => selection.toggle(track) } : null,
        selection.size ? { label: "Clear selection", hint: "Esc", onclick: () => selection.clear() } : null,
        "-",
        session.canWrite ? { label: many ? "Identify these songs by sound…" : "Identify by sound…", onclick: () => openIdentify(many ? selection.tracks : [track], { toast }) } : null,
        session.canWrite && track.album_key ? { label: "Match album on MusicBrainz…", onclick: () => openMatch(track.album_key, { toast }) } : null,
        mbRelease ? { label: "Open release on MusicBrainz", onclick: musicBrainz(`release/${mbRelease}`) } : null,
        mbRecording ? { label: "Open recording on MusicBrainz", onclick: musicBrainz(`recording/${mbRecording}`) } : null,
        !mbRelease && track.album
            ? { label: "Search MusicBrainz for album", onclick: musicBrainz(`search?type=release&query=${encodeURIComponent(`${track.album} ${track.artist ?? ""}`.trim())}`) }
            : null,
        "-",
        { label: "Copy title", onclick: copy(toast, title, "title") },
        track.artist ? { label: "Copy artist – title", onclick: copy(toast, `${track.artist} – ${title}`, "artist and title") } : null,
        { label: "Copy file path", onclick: copy(toast, track.path, "file path") },
    ];
}

/** Right-click menu of an album row. */
export function albumMenu(album, { toast }) {
    const folder = album.folder;
    return [
        { label: "Open album", onclick: go(`#/album/${encodeURIComponent(album.album_key)}`) },
        { label: "Show songs", onclick: go(`#/tracks?album=${encodeURIComponent(album.album_key)}`) },
        folder ? { label: "Show in Directories", onclick: go(`#/directories?path=${encodeURIComponent(folder)}`) } : null,
        "-",
        session.canWrite ? { label: "Match on MusicBrainz…", onclick: () => openMatch(album.album_key, { toast }) } : null,
        album.album ? { label: "Search MusicBrainz for album", onclick: musicBrainz(`search?type=release&query=${encodeURIComponent(`${album.album} ${album.album_artist ?? ""}`.trim())}`) } : null,
        "-",
        album.album ? { label: "Copy album name", onclick: copy(toast, album.album, "album name") } : null,
        folder ? { label: "Copy folder path", onclick: copy(toast, folder, "folder path") } : null,
    ];
}

/** Right-click menu of an artist row. */
export function artistMenu(artist, { toast }) {
    const name = artist.artist || "";
    return [
        { label: "Open artist", onclick: go(`#/albums?artist=${encodeURIComponent(artist.artist_key)}`) },
        name ? { label: "Show songs", onclick: go(`#/tracks?q=${encodeURIComponent(`artist:"${name}"`)}`) } : null,
        "-",
        name ? { label: "Search MusicBrainz for artist", onclick: musicBrainz(`search?type=artist&query=${encodeURIComponent(name)}`) } : null,
        name ? { label: "Copy artist name", onclick: copy(toast, name, "artist name") } : null,
    ];
}
