import { api } from "./api.js";
import { albumsView } from "./albums.js";
import { changesView } from "./changes.js";
import { h } from "./dom.js";
import { editorPanel } from "./editor.js";
import { jobTracker } from "./jobs.js";
import { Selection } from "./selection.js";
import { tracksView } from "./tracks.js";

const main = document.getElementById("main");
const statusBar = document.getElementById("status");
const search = document.getElementById("q");
const tabs = document.getElementById("tabs");
const selection = new Selection();

let toastTimer;
function toast(text, isError = false) {
  statusBar.textContent = text;
  statusBar.classList.toggle("error", isError);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (statusBar.textContent = ""), isError ? 12000 : 6000);
}

const jobs = jobTracker(document.getElementById("job"), {
  toast,
  onDone: (job) => {
    if (job.status === "succeeded") view?.reload?.();
  },
});

const editor = editorPanel(selection, {
  toast,
  onStaged: (cs) => {
    toast(`Staged changeset #${cs.id} (${Object.values(cs.counts).reduce((a, b) => a + b, 0)} files)`);
    location.hash = `#/changes/${cs.id}`;
  },
});

let view = null;

function parse() {
  const [path, query = ""] = location.hash.replace(/^#/, "").split("?");
  const parts = path.split("/").filter(Boolean);
  return { name: parts[0] || "tracks", id: parts[1], params: new URLSearchParams(query) };
}

function route() {
  const { name, id, params } = parse();
  view?.destroy?.();
  const q = name === "tracks" ? params.get("q") : null;
  search.value = q ?? "";
  tabs.replaceChildren(
    ...[["tracks", "Tracks"], ["albums", "Albums"], ["changes", "Changes"]].map(([key, label]) =>
      h("a", { href: `#/${key}`, class: key === name ? "active" : "" }, label)),
  );

  if (name === "changes") {
    view = changesView(id ? Number(id) : null, { toast, jobs });
    main.replaceChildren(view.el);
    return;
  }
  if (name === "albums") {
    view = albumsView(toast);
    main.replaceChildren(view.el);
    return;
  }
  const albumKey = params.get("album");
  view = tracksView({ albumKey, q }, selection, toast);
  const chip = albumKey
    ? h("div", { class: "chips" }, h("button", { title: "Show all tracks", onclick: () => (location.hash = "#/tracks") }, "Album filter ✕"))
    : null;
  main.replaceChildren(h("div", { class: "pane" }, chip, view.el), editor.el);
}

let searchTimer;
search.addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    const q = search.value.trim();
    location.hash = q ? `#/tracks?q=${encodeURIComponent(q)}` : "#/tracks";
  }, 250);
});

document.getElementById("scan").addEventListener("click", async () => {
  try {
    jobs.track(await api("/jobs/scan", { method: "POST" }));
  } catch (err) {
    toast(err.message, true);
  }
});

document.addEventListener("keydown", (e) => {
  const typing = e.target instanceof HTMLInputElement;
  if (e.key === "Escape") (typing ? e.target.blur() : selection.clear());
  else if (!typing && (e.metaKey || e.ctrlKey) && e.key === "a" && view?.selectAll) {
    e.preventDefault();
    view.selectAll();
  } else if (!typing && e.key === "/") {
    e.preventDefault();
    search.focus();
  }
});

window.addEventListener("hashchange", route);
route();
jobs.start();
