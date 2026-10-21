import { api } from "./api.js";
import { h } from "./dom.js";
import { confirmDialog } from "./confirm.js";

const when = (iso) => (iso ? new Date(`${iso}Z`).toLocaleString() : "never");

const fmtBytes = (n) => {
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    while (n >= 1024 && i < units.length - 1) {
        n /= 1024;
        i++;
    }
    return `${n.toFixed(i ? 1 : 0)} ${units[i]}`;
};

const scanText = (scan) => {
    if (!scan) return "never";
    const changes = [`${scan.added} added`, `${scan.updated} updated`, `${scan.removed} removed`, `${scan.moved} moved`].join(", ");
    const errors = scan.error_count ? `, ${scan.error_count} could not be read` : "";
    return `${when(scan.finished_at)}: ${scan.status === "failed" ? "failed" : changes}${errors}`;
};

/** Configuration and health of this installation, with the scan controls (administrators only). */
export function statusView({ toast, jobs }) {
    const el = h("div", { class: "list page status" });
    let timer = null;
    let shown = ""; // last data rendered: an unchanged page is not rebuilt, so a click is never lost to a refresh

    const section = (title, rows, actions = []) =>
        h(
            "section",
            { class: "panel" },
            h("h3", {}, title),
            h("table", { class: "kv" }, ...rows.map(([k, v]) => h("tr", {}, h("th", {}, k), h("td", {}, v)))),
            actions.length ? h("div", { class: "row" }, ...actions) : null,
        );

    async function start(path, message) {
        try {
            jobs.track(await api(path, { method: "POST" }));
            toast(message);
        } catch (err) {
            toast(err.message, true);
        }
    }

    async function navidrome(path, done) {
        try {
            const out = await api(`/integrations/navidrome${path}`, { method: "POST" });
            toast(done(out));
        } catch (err) {
            toast(err.message, true);
        }
    }

    async function load() {
        try {
            const s = await api("/system");
            if (JSON.stringify(s) === shown) return;
            shown = JSON.stringify(s);
            const warn = (text) => h("span", { class: "s-failed" }, text);
            const ok = (text) => h("span", { class: "dot ok" }, text);
            el.replaceChildren(
                h("h1", { class: "page-title" }, "Status"),
                h(
                    "div",
                    { class: "panels" },
                    ...[
                        section(
                            "Library",
                            [
                                ["Tracks indexed", s.tracks.toLocaleString()],
                                ...s.roots.map((r) => [
                                    r.exists ? "Folder" : "Folder (missing)",
                                    h("span", {}, r.path, " ", h("span", { class: "muted" }, `${r.tracks.toLocaleString()} tracks`), r.exists ? null : warn(" not found: is the volume mounted?")),
                                ]),
                                ["Last scan", scanText(s.last_scan)],
                                ["Last full rescan", scanText(s.last_full_scan)],
                                ["Jobs running or queued", s.active_jobs],
                            ],
                            [
                                h("button", { title: "Look for new, changed and removed files", onclick: () => start("/jobs/scan", "Scan started") }, "Scan"),
                                h(
                                    "button",
                                    {
                                        title: "Read every file again, even ones that look unchanged. Needed after an upgrade that records new information; slow on a big library.",
                                        onclick: async () =>
                                            (await confirmDialog({
                                                title: "Re-read every file?",
                                                message: "Every file in the library is read again, even ones that look unchanged.",
                                                detail: "This can take a long time on a large library. You can keep working while it runs.",
                                                confirmLabel: "Start full rescan",
                                            })) && start("/jobs/scan?full=true", "Full rescan started"),
                                    },
                                    "Full rescan",
                                ),
                            ],
                        ),
                        section("Watching for changes", [
                            ["File watcher", { off: "off", events: "on (file system events)", polling: "on (polling)" }[s.watcher]],
                            ["Scan at startup", s.scan_on_startup ? "yes" : "no"],
                            ["Periodic full scan", s.full_scan_interval_minutes ? `every ${s.full_scan_interval_minutes} minutes` : "off"],
                            ["Scan workers", s.scan_workers],
                        ]),
                        section("Safety", [
                            ["Read-only mode", s.read_only ? "on: nothing can be written to files" : "off"],
                            ["Sign-in required", s.auth_enabled ? "yes" : h("span", {}, warn("no"), " anyone who can reach this page can edit files")],
                            ["Backups before writes", s.backup_dir ? `${s.backup_dir} (kept ${s.backup_keep_days ? `${s.backup_keep_days} days` : "forever"})` : "off"],
                        ]),
                        section("MusicBrainz", [
                            ["Status", s.musicbrainz_configured ? ok("ready") : h("span", {}, warn("not set up"), " set OVERTURE_MUSICBRAINZ_USER_AGENT with contact details")],
                            ["Identifies as", s.musicbrainz_user_agent],
                        ]),
                        section(
                            "Navidrome",
                            [
                                ["Status", s.navidrome_configured ? ok("configured") : "not configured (optional)"],
                                ["Address", s.navidrome_url ?? ""],
                            ],
                            s.navidrome_configured
                                ? [
                                      h("button", { onclick: () => navidrome("/test", () => "Navidrome answered") }, "Test connection"),
                                      h("button", { onclick: () => navidrome("/rescan", () => "Navidrome rescan requested") }, "Rescan now"),
                                  ]
                                : [],
                        ),
                        section("Software", [
                            ["Version", s.version],
                            ["Database", `${s.database_path} (${fmtBytes(s.database_bytes)})`],
                            ["Schema revision", s.schema_revision ?? ""],
                        ]),
                    ],
                ),
            );
        } catch (err) {
            toast(err.message, true);
        }
    }

    load();
    timer = setInterval(load, 5000);
    return {
        el,
        reload: load,
        destroy: () => clearInterval(timer),
    };
}
