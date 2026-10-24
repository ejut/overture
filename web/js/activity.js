import { api } from "./api.js";
import { append, h } from "./dom.js";
import { icon } from "./icons.js";
import { describe } from "./jobs.js";
import { session } from "./session.js";

const NAMES = {
    scan: "Scanning the library",
    reconcile: "Checking the library",
    audit: "Running the audit",
    suggest_matches: "Finding MusicBrainz matches",
    apply: "Applying changes",
    undo: "Undoing changes",
};
const SHORT = { scan: "Scanning", reconcile: "Checking", audit: "Auditing", suggest_matches: "Matching", apply: "Applying", undo: "Undoing" };

const pretty = (kind) => NAMES[kind] ?? kind.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
const short = (kind) => SHORT[kind] ?? kind.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

const ago = (iso) => {
    const s = Math.max(0, (Date.now() - new Date(`${iso}Z`)) / 1000);
    if (s < 45) return "just now";
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    if (s < 86400) return `${Math.round(s / 3600)} h ago`;
    return `${Math.round(s / 86400)} d ago`;
};
const fmtBytes = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);

/**
 * The activity pill in the header and the status line in the footer.
 *  - The pill reads "Idle" or the running job (a spinner, its name, how far along) and opens a pop-over with
 *    every running job (with Cancel), the latest finished ones, and a link to the Jobs page.
 *  - The footer shows what the library holds on the left and what the last job did on the right.
 * `update(active)` is called by the job tracker on every poll.
 */
/** Replace an element's children, skipping the null/false entries that DOM replaceChildren would print as text. */
const fill = (el, ...kids) => (el.replaceChildren(), append(el, kids));

export function activity(pill, footer, { toast }) {
    let active = [];
    let recent = [];
    let stats = null;
    let panel = null;
    let refresh = null;

    // ---- the pill ----
    function drawPill() {
        pill.classList.toggle("on", active.length > 0);
        pill.setAttribute("aria-label", "Background activity");
        pill.setAttribute("aria-expanded", String(Boolean(panel)));
        if (!active.length) {
            fill(pill, h("span", { class: "act-dot" }), h("span", { class: "act-text" }, "Idle"));
            return;
        }
        const job = active[0];
        const fraction = job.total ? Math.min(1, job.progress / job.total) : null;
        fill(
            pill,
            h("span", { class: "act-spin" }),
            h("span", { class: "act-text" }, short(job.kind), job.status === "queued" ? " (queued)" : ""),
            job.total ? h("span", { class: "act-count" }, `${job.progress}/${job.total}`) : null,
            active.length > 1 ? h("span", { class: "act-more" }, `+${active.length - 1}`) : null,
            h("span", { class: `act-fill${fraction == null ? " indeterminate" : ""}`, style: fraction == null ? "" : `transform:scaleX(${fraction})` }),
        );
    }

    // ---- the pop-over ----
    const bar = (job) => {
        const fraction = job.total ? Math.min(1, job.progress / job.total) : null;
        return h("div", { class: `act-bar${fraction == null ? " indeterminate" : ""}` }, h("span", { style: fraction == null ? "" : `width:${fraction * 100}%` }));
    };

    async function cancel(job) {
        try {
            await api(`/jobs/${job.id}/cancel`, { method: "POST" });
        } catch (err) {
            toast(err.message, true);
        }
    }

    function drawPanel() {
        if (!panel) return;
        const running = active.map((job) =>
            h(
                "div",
                { class: "act-job" },
                h(
                    "div",
                    { class: "act-job-head" },
                    h("strong", {}, pretty(job.kind)),
                    h("span", { class: "muted" }, job.status === "queued" ? "waiting" : job.total ? `${job.progress} of ${job.total}` : "working…"),
                    h("span", { class: "spacer" }),
                    session.canWrite ? h("button", { class: "act-cancel", onclick: () => cancel(job) }, "Cancel") : null,
                ),
                bar(job),
            ),
        );
        const done = recent.filter((j) => !["queued", "running"].includes(j.status)).slice(0, 6);
        fill(
            panel,
            h("div", { class: "act-head" }, h("strong", {}, "Activity"), h("span", { class: "spacer" }), h("a", { href: "#/jobs", onclick: () => close() }, "All jobs")),
            running.length ? h("div", { class: "act-section" }, ...running) : h("div", { class: "act-empty" }, h("span", { class: "act-check" }, icon("check")), "Nothing is running."),
            done.length ? h("div", { class: "act-sub" }, "Recent") : null,
            ...done.map((job) =>
                h(
                    "div",
                    { class: `act-recent r-${job.status}` },
                    h("span", { class: "act-state" }, icon(job.status === "succeeded" ? "check" : job.status === "failed" ? "alert" : "close")),
                    h("div", { class: "act-recent-text" }, h("div", {}, pretty(job.kind)), h("div", { class: "muted" }, job.status === "failed" ? job.error : describe(job))),
                    h("span", { class: "muted act-when" }, ago(job.finished_at || job.created_at)),
                ),
            ),
        );
        place();
    }

    function place() {
        if (!panel) return;
        const box = pill.getBoundingClientRect();
        panel.style.top = `${box.bottom + 8}px`;
        panel.style.right = `${Math.max(8, window.innerWidth - box.right)}px`;
    }

    async function loadRecent() {
        try {
            recent = await api("/jobs?limit=10");
        } catch {
            /* the list is a convenience */
        }
        drawPanel();
        drawFooter();
    }

    function close() {
        if (!panel) return;
        panel.remove();
        panel = null;
        clearInterval(refresh);
        document.removeEventListener("mousedown", outside, true);
        document.removeEventListener("keydown", keys, true);
        window.removeEventListener("resize", place);
        drawPill();
    }
    const outside = (e) => panel && !panel.contains(e.target) && !pill.contains(e.target) && close();
    const keys = (e) => e.key === "Escape" && (e.stopPropagation(), close());

    pill.addEventListener("click", () => {
        if (panel) return close();
        panel = h("div", { id: "activity", role: "dialog", "aria-label": "Background activity" });
        document.body.append(panel);
        document.addEventListener("mousedown", outside, true);
        document.addEventListener("keydown", keys, true);
        window.addEventListener("resize", place);
        drawPanel();
        drawPill();
        loadRecent();
        refresh = setInterval(loadRecent, 3000);
    });

    // ---- the footer ----
    function drawFooter() {
        const left = stats
            ? [`${stats.tracks.toLocaleString()} songs`, `${stats.albums.toLocaleString()} albums`, `${stats.artists.toLocaleString()} artists`, fmtBytes(stats.bytes)].join("  ·  ")
            : "";
        let right = "";
        if (active.length) {
            const job = active[0];
            right = `${pretty(job.kind)}${job.total ? ` ${job.progress}/${job.total}` : "…"}`;
        } else {
            const last = recent.find((j) => j.status === "succeeded" && j.kind === "scan") ?? recent.find((j) => j.status === "succeeded");
            if (last) right = `Last ${last.kind.replace(/_/g, " ")} ${ago(last.finished_at || last.created_at)}`;
        }
        footer.replaceChildren(
            h("span", { class: "foot-left" }, left),
            h("span", { class: "spacer" }),
            h("span", { class: `foot-right${active.length ? " busy" : ""}` }, active.length ? h("span", { class: "act-spin small" }) : null, right),
        );
    }

    async function loadStats() {
        try {
            stats = await api("/stats");
        } catch {
            /* the footer just stays empty */
        }
        drawFooter();
    }

    window.addEventListener("overture:badges", loadStats);
    window.addEventListener("overture:changed", loadStats);
    drawPill();

    return {
        /** Called with the active jobs on every poll. */
        update(next) {
            const was = active.length;
            active = next;
            drawPill();
            drawPanel();
            drawFooter();
            if (was && !next.length) {
                loadStats();
                loadRecent();
            }
        },
        /** Signed in: fetch what the footer shows. */
        start() {
            loadStats();
            loadRecent();
        },
        stop() {
            close();
            stats = null;
            recent = [];
            footer.replaceChildren();
        },
    };
}
