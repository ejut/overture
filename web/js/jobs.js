import { api } from "./api.js";
import { h } from "./dom.js";

/** Polls active jobs, shows progress in the header and announces finished ones. */
export function jobTracker(indicator, { onDone, toast }) {
    let known = new Map(); // id -> last seen job
    let timer = null;
    let stopped = false;

    async function poll() {
        if (stopped) return;
        let active = [];
        try {
            active = await api("/jobs?active=true");
        } catch {
            /* server restarting; try again */
        }
        const now = new Map(active.map((j) => [j.id, j]));
        // Mutate rather than replace: a job passed to track() while this poll was in flight
        // is not in `now` yet and must not be forgotten.
        for (const [id, job] of [...known]) {
            if (!now.has(id)) {
                known.delete(id);
                finished(id, job);
            }
        }
        for (const [id, job] of now) known.set(id, job);
        render(active);
        timer = setTimeout(poll, active.length ? 1000 : 10000);
    }

    async function finished(id, last) {
        try {
            const job = await api(`/jobs/${id}`);
            if (job.status === "queued" || job.status === "running") {
                known.set(id, job); // the poll that missed it started before it was queued
                return;
            }
            const text = describe(job);
            toast(text, job.status === "failed");
            onDone(job);
        } catch {
            onDone(last);
        }
    }

    function render(active) {
        indicator.classList.toggle("on", active.length > 0);
        if (!active.length) return indicator.replaceChildren();
        const job = active[0];
        const label = `${job.kind.replace("_", " ")}${job.status === "queued" ? " (queued)" : ""}`;
        indicator.replaceChildren(
            ...[
                label,
                job.total ? h("progress", { max: job.total, value: job.progress }) : null,
                job.total ? `${job.progress}/${job.total}` : null,
                active.length > 1 ? `+${active.length - 1}` : null,
            ].filter((part) => part != null),
        );
    }

    return {
        start() {
            stopped = false;
            return poll();
        },
        stop() {
            stopped = true;
            clearTimeout(timer);
            known.clear();
            render([]);
        },
        /** Follow a job we just started, even if it finishes before the next poll sees it. */
        track(job) {
            stopped = false;
            known.set(job.id, job);
            render([job]); // visible at once, even if the job ends before the first poll
            clearTimeout(timer);
            return poll();
        },
    };
}

export function describe(job) {
    const r = job.result ?? {};
    const name = job.kind.replace("_", " ");
    if (job.status === "failed") return `${name} failed: ${job.error}`;
    if (job.status === "cancelled") return `${name} cancelled`;
    if (job.kind === "suggest_matches") return `matching: ${r.suggested} suggestions from ${r.albums} albums (${r.unclear} unclear, ${r.not_found} not found)`;
    if (job.kind === "audit") return `audit: ${r.findings} findings in ${r.tracks} tracks`;
    if (job.kind === "scan" || job.kind === "reconcile") {
        return `${name}: ${r.added} added, ${r.updated} updated, ${r.removed} removed, ${r.moved} moved`;
    }
    if (r.status) return `${name}: ${r.done} done, ${r.conflicts} conflicts, ${r.failed} failed`;
    return `${name} finished`;
}

/** Wait for a background job to end; resolves with the finished job. */
export async function finished(job) {
    for (let delay = 250; ; delay = Math.min(delay * 1.5, 1500)) {
        const now = await api(`/jobs/${job.id}`);
        if (now.status !== "queued" && now.status !== "running") return now;
        await new Promise((r) => setTimeout(r, delay));
    }
}
