import { api } from "./api.js";
import { h } from "./dom.js";
import { extension, formatAdded, formatLength } from "./logic.js";

const cache = new Map(); // track id -> what the file said; dropped when files change
let listening = false;

const CHANNELS = { 1: "mono", 2: "stereo", 6: "5.1", 8: "7.1" };

function bytes(n) {
    if (n == null) return "";
    const units = ["B", "KB", "MB", "GB"];
    let i = 0;
    while (n >= 1024 && i < units.length - 1) {
        n /= 1024;
        i++;
    }
    return `${n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)} ${units[i]}`;
}

const kHz = (hz) => `${+(hz / 1000).toFixed(1)} kHz`;

/** "FLAC, lossless" / "MP3, lossy": what kind of file this is. */
const kindName = (info) => {
    const names = {
        MP3: "MP3",
        MP4: info.codec === "alac" ? "ALAC" : "AAC",
        OggVorbis: "Ogg Vorbis",
        OggOpus: "Opus",
        ASF: "WMA",
        WAVE: "WAV",
        WavPack: "WavPack",
        TrueAudio: "TTA",
        MonkeysAudio: "APE",
    };
    return names[info.kind] ?? info.kind;
};

function qualityLine(info) {
    const parts = [];
    if (info.sample_rate) parts.push(kHz(info.sample_rate));
    if (info.bits_per_sample && info.lossless) parts.push(`${info.bits_per_sample}-bit`);
    if (info.channels) parts.push(CHANNELS[info.channels] ?? `${info.channels} channels`);
    return parts.join(" · ");
}

const bitrateLine = (info) => (info.bitrate ? `${Math.round(info.bitrate / 1000).toLocaleString()} kbps${info.bitrate_mode ? ` ${info.bitrate_mode}` : ""}` : "");

const row = (label, value) => (value ? h("div", { class: "info-row" }, h("span", { class: "info-k" }, label), h("span", { class: "info-v", title: String(value) }, value)) : null);

/** Facts about the selected song(s): the file's format and quality, its tag version, size, dates. */
export function infoBody(tracks) {
    if (!listening) {
        listening = true;
        window.addEventListener("overture:changed", () => cache.clear());
    }
    const body = h("div", { class: "info" });
    if (tracks.length === 1) {
        const t = tracks[0];
        const paint = (info) =>
            body.replaceChildren(
                ...[
                    row("Format", `${kindName(info)}, ${info.lossless ? "lossless" : "lossy"}`),
                    row("Quality", qualityLine(info)),
                    row("Bitrate", bitrateLine(info)),
                    row("Tags", info.tag_formats.join(" + ") || "none"),
                    row("Length", formatLength(t.length_s)),
                    row("Size", bytes(info.size)),
                    row("Encoder", info.encoder),
                    row("Added", formatAdded(t.added_ns)),
                    row("Modified", formatAdded(info.modified_ns)),
                ].filter(Boolean),
            );
        const known = cache.get(t.id);
        if (known) paint(known);
        else {
            body.replaceChildren(h("div", { class: "muted" }, "Reading the file…"));
            api(`/tracks/${t.id}/info`)
                .then((info) => {
                    cache.set(t.id, info);
                    paint(info);
                })
                .catch((err) => body.replaceChildren(h("div", { class: "muted" }, err.message)));
        }
        return body;
    }
    // several songs: what can be told from the index
    const total = tracks.reduce((sum, t) => sum + (t.length_s || 0), 0);
    const tally = (values) => {
        const counts = new Map();
        for (const v of values) counts.set(v, (counts.get(v) ?? 0) + 1);
        return [...counts]
            .sort((a, b) => b[1] - a[1])
            .map(([v, n]) => `${v} × ${n}`)
            .join(", ");
    };
    body.append(
        ...[
            row("Songs", tracks.length.toLocaleString()),
            row("Total length", formatLength(total)),
            row("Formats", tally(tracks.map((t) => extension(t.path).toUpperCase() || "?"))),
            row(
                "ID3 version",
                tally(
                    tracks
                        .map((t) => t.tags.id3_version)
                        .filter(Boolean)
                        .map((v) => `v${v}`),
                ),
            ),
        ].filter(Boolean),
    );
    return body;
}
