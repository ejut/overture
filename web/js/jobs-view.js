import { api } from "./api.js";
import { h } from "./dom.js";
import { describe } from "./jobs.js";
import { session } from "./session.js";

const when = (iso) => (iso ? new Date(iso + "Z").toLocaleString() : "");
const seconds = (job) => {
    if (!job.started_at) return "";
    const end = job.finished_at ? new Date(job.finished_at + "Z") : new Date();
    return `${Math.max(0, (end - new Date(job.started_at + "Z")) / 1000).toFixed(1)}s`;
};

/** Recent background jobs with their results, errors and (for scans) the files that could not be read. */
export function jobsView({ toast }) {
    const el = h("div", { class: "list page jobs-page" });
    let timer = null;

    async function load() {
        try {
            const jobs = await api("/jobs?limit=100");
            const rows = jobs.flatMap((job) => {
                const errors = job.result?.errors ?? [];
                const main = h(
                    "tr",
                    {},
                    h("td", { class: "num" }, job.id),
                    h("td", {}, job.kind.replace("_", " ")),
                    h("td", {}, h("span", { class: `status-pill s-${job.status}` }, job.status), job.total && job.status === "running" ? ` ${job.progress}/${job.total}` : ""),
                    h("td", { class: "muted" }, when(job.created_at)),
                    h("td", { class: "num muted" }, seconds(job)),
                    h("td", { class: "wrap" }, job.status === "failed" ? h("span", { class: "err" }, job.error) : job.status === "succeeded" ? describe(job) : ""),
                    h(
                        "td",
                        {},
                        session.canWrite && ["queued", "running"].includes(job.status)
                            ? h(
                                  "button",
                                  {
                                      onclick: async () => {
                                          try {
                                              await api(`/jobs/${job.id}/cancel`, { method: "POST" });
                                              load();
                                          } catch (e) {
                                              toast(e.message, true);
                                          }
                                      },
                                  },
                                  "Cancel",
                              )
                            : "",
                    ),
                );
                const detail = errors.length
                    ? [
                          h(
                              "tr",
                              {},
                              h("td", {}),
                              h(
                                  "td",
                                  { colspan: 6, class: "wrap" },
                                  h(
                                      "details",
                                      {},
                                      h("summary", { class: "muted" }, `${job.result.error_count} file(s) could not be read or were skipped`),
                                      ...errors.map((e) => h("div", { class: "muted" }, `${e.path}: ${e.error}`)),
                                  ),
                              ),
                          ),
                      ]
                    : [];
                return [main, ...detail];
            });
            el.replaceChildren(
                h("h1", { class: "page-title" }, "Jobs"),
                h("p", { class: "muted lede" }, "Scans, matching and other background work. This list refreshes by itself."),
                jobs.length
                    ? h(
                          "table",
                          { class: "grid rounded" },
                          h(
                              "colgroup",
                              {},
                              h("col", { style: "width:44px" }),
                              h("col", { style: "width:130px" }),
                              h("col", { style: "width:120px" }),
                              h("col", { style: "width:170px" }),
                              h("col", { style: "width:60px" }),
                              h("col"),
                              h("col", { style: "width:70px" }),
                          ),
                          h("thead", {}, h("tr", {}, ...["#", "Job", "Status", "Queued", "Took", "Result", ""].map((t, i) => h("th", { class: i === 0 || i === 4 ? "num" : "" }, t)))),
                          h("tbody", {}, ...rows),
                      )
                    : h("section", { class: "panel empty-state" }, h("strong", {}, "No jobs yet"), h("div", { class: "muted" }, "Scan the library or look for matches and they show up here.")),
            );
        } catch (err) {
            toast(err.message, true);
        }
        timer = setTimeout(load, 3000);
    }
    load();
    return { el, reload: load, destroy: () => clearTimeout(timer) };
}
