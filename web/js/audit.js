import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { session } from "./session.js";

const PAGE = 100;

/** Library health: run the audit, browse findings by check, stage suggested fixes. */
export function auditView(selectedCheck, { toast, jobs }) {
    const list = h("div", { class: "cs-list" });
    const detail = h("div", { class: "detail" }, h("div", { class: "empty" }, "Select a check."));
    const el = h("div", { class: "split" }, list, detail);
    let current = selectedCheck ?? null;
    let showDismissed = false;
    let summary = null;

    const guard =
        (fn) =>
        async (...args) => {
            try {
                await fn(...args);
            } catch (err) {
                toast(err.message, true);
            }
        };

    async function loadSummary() {
        summary = await api("/audit/summary");
        const total = summary.checks.reduce((n, c) => n + c.total, 0);
        const run = session.canWrite
            ? h(
                  "button",
                  {
                      class: "primary",
                      onclick: guard(async () => jobs.track(await api("/audit/run", { method: "POST" }))),
                  },
                  "Run audit",
              )
            : null;
        list.replaceChildren(
            h("div", { class: "cs" }, run, " ", h("span", { class: "muted" }, summary.last_run ? `last run ${new Date(summary.last_run + "Z").toLocaleString()}` : "never run")),
            ...summary.checks.map((c) =>
                h(
                    "div",
                    {
                        class: `cs ${c.name === current ? "sel" : ""}`,
                        onclick: () => (location.hash = `#/audit/${c.name}`),
                    },
                    h("div", {}, c.title),
                    h("div", { class: "muted" }, c.total === 0 ? "none" : severityText(c.counts), c.fixable ? " · fixable" : ""),
                ),
            ),
            h("div", { class: "cs muted" }, `${total} open, ${summary.dismissed} dismissed`),
        );
    }

    const severityText = (counts) =>
        ["error", "warning", "info"]
            .filter((s) => counts[s])
            .map((s) => `${counts[s]} ${s}`)
            .join(", ");

    async function open(name) {
        current = name;
        if (!summary) await loadSummary();
        list.querySelectorAll(".cs").forEach((n) => n.classList.remove("sel"));
        const check = summary.checks.find((c) => c.name === name);
        if (!check) return;
        const body = h("tbody");
        const more = h("button", {}, "Load more");
        let after = 0;

        const loadItems = async () => {
            const page = await api(`/audit/findings${qs({ check: name, after, limit: PAGE, dismissed: showDismissed ? "true" : "" })}`);
            body.append(...page.items.map((f) => row(f)));
            after = page.next_after ?? 0;
            more.style.display = page.next_after ? "" : "none";
            if (after === 0 && !body.children.length) body.append(h("tr", {}, h("td", { colspan: 3, class: "empty" }, showDismissed ? "Nothing dismissed." : "No findings.")));
        };
        more.addEventListener("click", guard(loadItems));

        const stageAll = guard(async () => {
            const cs = await api("/audit/stage", {
                method: "POST",
                body: { check: name },
            });
            location.hash = `#/changes/${cs.id}`;
        });
        const toggle = h(
            "label",
            { class: "muted" },
            h("input", {
                type: "checkbox",
                checked: showDismissed,
                onchange: (e) => {
                    showDismissed = e.target.checked;
                    open(name);
                },
            }),
            " show dismissed",
        );

        detail.replaceChildren(
            h(
                "div",
                { class: "bar" },
                h("strong", {}, check.title),
                h("span", { class: "muted" }, check.description),
                h("span", { class: "spacer" }),
                toggle,
                session.canWrite && check.fixable && check.total ? h("button", { class: "primary", onclick: stageAll }, "Stage all fixes") : null,
            ),
            h(
                "table",
                { class: "grid" },
                h("colgroup", {}, h("col", { style: "width:70px" }), h("col"), h("col", { style: "width:230px" })),
                h("thead", {}, h("tr", {}, h("th", {}, "Severity"), h("th", {}, "Finding"), h("th", {}, ""))),
                body,
            ),
            h("div", { class: "foot" }, more),
        );
        await loadItems();
    }

    /** Which albums (or files) a finding is about, linked to the album page. */
    function context(f) {
        const albums = f.albums.map((a) =>
            h(
                "div",
                { class: "ctx" },
                h("a", { href: `#/album/${encodeURIComponent(a.album_key)}` }, a.album || "(no album)"),
                a.album_artist ? ` · ${a.album_artist}` : "",
                a.album ? "" : h("span", { class: "muted" }, ` ${a.folder}`),
                f.track_ids.length > 1 ? h("span", { class: "muted" }, ` · ${a.track_count} track${a.track_count === 1 ? "" : "s"}`) : "",
            ),
        );
        if (f.album_total > f.albums.length) albums.push(h("div", { class: "ctx muted" }, `and ${f.album_total - f.albums.length} more album${f.album_total - f.albums.length === 1 ? "" : "s"}`));
        if (f.files.length) albums.push(h("div", { class: "ctx muted" }, f.files.join(", ")));
        return h("div", {}, ...albums);
    }

    function row(f) {
        const reload = () => {
            summary = null;
            loadSummary().then(() => open(current));
        };
        const act = (fn) =>
            guard(async () => {
                await fn();
                reload();
            });
        return h(
            "tr",
            {},
            h("td", {}, h("span", { class: `sev-${f.severity}` }, f.severity)),
            h(
                "td",
                { class: "wrap", title: f.message },
                h("div", {}, f.message, " ", h("span", { class: "muted" }, `(${f.track_ids.length} track${f.track_ids.length === 1 ? "" : "s"})`)),
                context(f),
            ),
            h(
                "td",
                {},
                h("a", { href: `#/tracks?ids=${f.track_ids.slice(0, 500).join(",")}` }, "Tracks"),
                " ",
                session.canWrite && f.fixable
                    ? h(
                          "button",
                          {
                              onclick: guard(async () => {
                                  const cs = await api(`/audit/findings/${f.id}/stage`, {
                                      method: "POST",
                                  });
                                  location.hash = `#/changes/${cs.id}`;
                              }),
                          },
                          "Stage fix",
                      )
                    : null,
                " ",
                session.canWrite
                    ? h(
                          "button",
                          {
                              onclick: act(() => api(`/audit/findings/${f.id}/${showDismissed ? "restore" : "dismiss"}`, { method: "POST" })),
                          },
                          showDismissed ? "Restore" : "Dismiss",
                      )
                    : null,
            ),
        );
    }

    guard(async () => {
        await loadSummary();
        if (current) await open(current);
    })();
    return {
        el,
        reload: guard(async () => {
            summary = null;
            await loadSummary();
            if (current) await open(current);
        }),
        destroy() {},
    };
}
