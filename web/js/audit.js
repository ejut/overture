import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { confirmDialog } from "./confirm.js";
import { visit } from "./navtrail.js";
import { session } from "./session.js";

const PAGE = 100;

/** Library health: run the audit, browse findings by check, stage suggested fixes. */
export function auditView(selectedCheck, { toast, jobs }) {
    const list = h("div", { class: "cs-list audit-list" });
    const detail = h("div", { class: "detail audit-detail" }, h("div", { class: "empty" }, "Select a check."));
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
        const worst = (counts) => (counts.error ? "error" : counts.warning ? "warning" : counts.info ? "info" : "ok");
        list.replaceChildren(
            h(
                "div",
                { class: "audit-top" },
                h("h1", { class: "page-title" }, "Audit"),
                h("div", { class: "muted" }, summary.last_run ? `Last run ${new Date(summary.last_run + "Z").toLocaleString()}` : "Never run"),
                h("div", { class: "audit-total" }, h("strong", {}, total.toLocaleString()), " open", h("span", { class: "muted" }, ` · ${summary.dismissed} dismissed`)),
                run,
            ),
            ...summary.checks.map((c) =>
                h(
                    "div",
                    {
                        class: `check-item ${c.name === current ? "sel" : ""}`,
                        "data-check": c.name,
                        onclick: () => {
                            if (c.name === current) return;
                            // the address follows without a navigation: only the findings change, the page stays
                            history.pushState(null, "", `#/audit/${c.name}`);
                            visit();
                            guard(open)(c.name);
                        },
                    },
                    h("span", { class: `dot sev-${worst(c.counts)}`, title: worst(c.counts) }),
                    h(
                        "div",
                        { class: "check-text" },
                        h("div", { class: "check-title" }, c.title),
                        h("div", { class: "muted check-sub" }, c.total === 0 ? "All clear" : severityText(c.counts), c.fixable ? " · fixable" : ""),
                    ),
                    c.total ? h("span", { class: "count-pill" }, c.total.toLocaleString()) : null,
                ),
            ),
        );
    }

    const severityText = (counts) =>
        ["error", "warning", "info"]
            .filter((s) => counts[s])
            .map((s) => `${counts[s]} ${s}`)
            .join(", ");

    let opening = 0;
    async function open(name) {
        const mine = ++opening;
        current = name;
        if (!summary) await loadSummary();
        list.querySelectorAll(".check-item").forEach((n) => n.classList.toggle("sel", n.dataset.check === name));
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
            location.hash = `#/staged?id=${cs.id}`;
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

        await loadItems(); // fetch the first page before swapping, so the old findings stay up until the new ones are ready
        if (mine !== opening) return; // another check was chosen meanwhile
        detail.replaceChildren(
            h(
                "div",
                { class: "audit-head" },
                h("div", { class: "audit-head-text" }, h("h2", {}, check.title), h("div", { class: "muted" }, check.description)),
                toggle,
                session.canWrite && check.fixable && check.total ? h("button", { class: "primary", onclick: stageAll }, "Stage all fixes") : null,
                session.canWrite && name === "duplicates" && check.total
                    ? h(
                          "button",
                          {
                              class: "primary",
                              title: "For every group, keep the suggested copy and move the others to the trash",
                              onclick: guard(async () => {
                                  if (
                                      !(await confirmDialog({
                                          title: "Trash the other copies?",
                                          message: `In all ${check.total} duplicate groups the suggested copy is kept and the other copies are moved to the trash.`,
                                          detail: "You can restore them from the Trash page.",
                                          confirmLabel: "Keep suggested, trash the rest",
                                          danger: true,
                                      }))
                                  )
                                      return;
                                  const out = await api("/duplicates/resolve-all", { method: "POST" });
                                  toast(`Moved ${out.moved} file${out.moved === 1 ? "" : "s"} to the trash${out.errors.length ? `; ${out.errors.length} failed` : ""}`, out.errors.length > 0);
                                  summary = null;
                                  await loadSummary();
                                  await open(current);
                              }),
                          },
                          "Keep suggested, trash the rest",
                      )
                    : null,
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
        const tr = h(
            "tr",
            {},
            h("td", {}, h("span", { class: `sev-pill sev-${f.severity}` }, f.severity)),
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
                session.canWrite && f.check === "duplicates" ? h("button", { onclick: () => toggleCompare(tr, f) }, "Compare…") : null,
                " ",
                session.canWrite && f.fixable
                    ? h(
                          "button",
                          {
                              onclick: guard(async () => {
                                  const cs = await api(`/audit/findings/${f.id}/stage`, {
                                      method: "POST",
                                  });
                                  location.hash = `#/staged?id=${cs.id}`;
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
        return tr;
    }

    const fmtSize = (n) => `${(n / 1048576).toFixed(1)} MB`;

    /** Show the copies of a duplicated track side by side under its row, to pick the one to keep. */
    async function toggleCompare(tr, f) {
        if (tr.nextElementSibling?.classList.contains("compare")) return tr.nextElementSibling.remove();
        const box = h("td", { colspan: 3 }, "Loading…");
        const panel = h("tr", { class: "compare" }, box);
        tr.after(panel);
        try {
            const cmp = await api(`/duplicates/${f.id}`);
            let keep = cmp.suggested_keep;
            const radios = [];
            const rows = cmp.copies.map((c) => {
                const radio = h("input", { type: "radio", name: `keep-${f.id}`, checked: c.id === keep, onchange: () => (keep = c.id) });
                radios.push(radio);
                return h(
                    "tr",
                    {},
                    h("td", {}, radio),
                    h("td", {}, c.format),
                    h("td", { class: "num" }, fmtSize(c.size)),
                    h("td", { class: "num" }, c.bitrate ? `${Math.round(c.bitrate / 1000)} kbps` : ""),
                    h("td", { class: "num" }, c.length_s ? `${Math.floor(c.length_s / 60)}:${String(Math.round(c.length_s % 60)).padStart(2, "0")}` : ""),
                    h("td", { class: "num" }, `${c.tag_count} tags`),
                    h("td", {}, c.has_cover ? "cover" : "no cover"),
                    h("td", { class: "muted", title: c.path }, c.path),
                );
            });
            box.replaceChildren(
                h(
                    "div",
                    { class: "muted" },
                    "Keep one copy; the others are moved to the trash (Trash tab) and can be restored. The suggestion prefers lossless, then bitrate, tags and cover, then the oldest file.",
                ),
                h(
                    "table",
                    { class: "plain cmp" },
                    h("thead", {}, h("tr", {}, ...["Keep", "Format", "Size", "Bitrate", "Length", "Tags", "Cover", "File"].map((t) => h("th", {}, t)))),
                    h("tbody", {}, ...rows),
                ),
                h(
                    "div",
                    { class: "row" },
                    h(
                        "button",
                        {
                            class: "primary",
                            onclick: guard(async () => {
                                const out = await api(`/duplicates/${f.id}/resolve`, { method: "POST", body: { keep_id: keep } });
                                toast(
                                    `Moved ${out.moved} file${out.moved === 1 ? "" : "s"} to the trash${out.errors.length ? `; ${out.errors.length} failed: ${out.errors[0].error}` : ""}`,
                                    out.errors.length > 0,
                                );
                                summary = null;
                                await loadSummary();
                                await open(current);
                            }),
                        },
                        "Keep selected, trash the others",
                    ),
                ),
            );
        } catch (err) {
            box.textContent = err.message;
        }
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
