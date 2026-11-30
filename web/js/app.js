import { clearable } from "./clear.js";
import { api, qs } from "./api.js";
import { accountView } from "./account.js";
import { loadPrefs } from "./prefsload.js";
import { applyLook } from "./appearance.js";
import { albumView } from "./album.js";
import { albumsView } from "./albums.js";
import { artistView } from "./artist.js";
import { artistsView } from "./artists.js";
import { settingsView } from "./settings.js";
import { statusView } from "./status.js";
import { auditView } from "./audit.js";
import { authScreen } from "./auth.js";
import { changesView } from "./changes.js";
import { bucketOf } from "./logic.js";
import { h } from "./dom.js";
import { installControls } from "./controls.js";
import { organizeView } from "./organize.js";
import { canGoBack, canGoForward, goBack, goForward, onTrail, visit } from "./navtrail.js";
import { openShortcuts } from "./shortcuts.js";
import { toast } from "./toast.js";
import { attachSuggestions } from "./suggest.js";
import { carryFilters, filterBar } from "./filterbar.js";
import { icon } from "./icons.js";
import { directoriesView } from "./directories.js";
import { editorPanel } from "./editor.js";
import { activeKey, renderSidebar, sidebarFold } from "./nav.js";
import { overviewView } from "./overview.js";
import { openMatch } from "./match.js";
import { jobsView } from "./jobs-view.js";
import { activity } from "./activity.js";
import { jobTracker } from "./jobs.js";
import { Selection } from "./selection.js";
import { selectionStatus } from "./selstatus.js";
import { session } from "./session.js";
import { suggestionsView } from "./suggestions.js";
import { trashView } from "./trash.js";
import { tracksView } from "./tracks.js";

const main = document.getElementById("main");
const search = document.getElementById("q");
const side = document.getElementById("side");
document.getElementById("searchbox").prepend(icon("search"));
const backButton = document.getElementById("backbtn");
backButton.append(icon("chevron"));
backButton.addEventListener("click", goBack);
const forwardButton = document.getElementById("fwdbtn");
forwardButton.append(icon("chevron"));
forwardButton.addEventListener("click", goForward);
onTrail(() => {
    backButton.disabled = !canGoBack();
    forwardButton.disabled = !canGoForward();
});
backButton.disabled = forwardButton.disabled = true;
const helpButton = document.getElementById("helpbtn");
helpButton.append(icon("help"));
helpButton.addEventListener("click", openShortcuts);
const sideToggle = document.getElementById("sidetoggle");
sideToggle.append(icon("sidebar"));
sidebarFold(side, sideToggle);
const selection = new Selection();

const activityBar = activity(document.getElementById("job"), document.getElementById("status"), { toast, extra: selectionStatus(selection) });
const jobs = jobTracker(document.getElementById("job"), {
    toast,
    onUpdate: (active) => activityBar.update(active),
    onDone: (job) => {
        refreshBadges();
        if (job.status === "succeeded") view?.reload?.();
    },
});

const editor = editorPanel(selection, {
    toast,
    // Edits written straight to the files: refresh the edited rows in place, without leaving the page.
    onApplied: refreshSelected,
    onStaged: (cs) => {
        location.hash = `#/staged?id=${cs.id}`;
    },
});
async function refreshSelected(ids) {
    for (let i = 0; i < ids.length; i += 500) {
        const page = await api(`/tracks${qs({ ids: ids.slice(i, i + 500).join(","), limit: 500 })}`);
        const fresh = new Map(page.items.map((t) => [t.id, t]));
        for (const old of selection.tracks) if (fresh.has(old.id)) Object.assign(old, fresh.get(old.id));
    }
    view?.repaint?.();
    selection.refresh(); // the edit panel shows the new values
}

const SETTINGS_PAGES = {
    library: { groups: ["Library", "Watching", "Tags"], title: "Library settings" },
    safety: { groups: ["Safety"], title: "Safety settings" },
    integrations: { groups: ["MusicBrainz", "Discogs", "AcoustID", "Cover art sources"], title: "Integrations" },
};

let activePage = "";
let badges = {};

function drawSidebar() {
    renderSidebar(side, session.canWrite, activePage, badges);
}

async function refreshBadges() {
    try {
        const [changesets, matches] = await Promise.all([api("/changesets/counts"), api("/enrich/suggestions?limit=1")]);
        badges = { staged: changesets.staged ?? 0, matches: matches.counts.open ?? 0 };
        drawSidebar();
    } catch {
        /* the badge is a convenience */
    }
}

window.addEventListener("overture:badges", refreshBadges);
// the ID3 setting changed: Year/Date wording in the panel and the tables
window.addEventListener("overture:prefs", () => {
    editor.rerender?.();
    if (document.body.dataset.mode === "app" && /^#\/(tracks|search|album|artist|directories)/.test(location.hash)) route();
});
// files were rewritten from a dialog: redraw the page behind it
window.addEventListener("overture:changed", () => {
    refreshSelected(selection.tracks.map((t) => t.id)).catch(() => {});
    view?.reload?.();
});

setInterval(() => {
    if (document.body.dataset.mode === "app" && !document.hidden) refreshBadges();
}, 30000);

applyLook();

let view = null;
let started = false;

// ---- authentication -------------------------------------------------------

/** The public demo: say that the music is made up and resets, and where the real thing is. */
function showDemoBanner() {
    if (document.getElementById("demo-banner")) return;
    document.body.prepend(
        h(
            "div",
            { id: "demo-banner" },
            h("strong", {}, "Demo"),
            " · a made-up library and stand-ins for MusicBrainz and the cover sources. Edit away: everything resets every hour. ",
            h("a", { href: "https://github.com/ejut/overture", target: "_blank", rel: "noopener noreferrer" }, "Overture on GitHub"),
        ),
    );
}

async function boot() {
    try {
        const status = await api("/auth/status");
        session.authEnabled = status.auth_enabled;
        session.demo = Boolean(status.demo);
        if (status.demo) showDemoBanner();
        if (status.setup_required || !status.user) return showAuth(status);
        signedIn(status.user);
    } catch (err) {
        main.replaceChildren(h("div", { class: "empty" }, `Cannot reach the server: ${err.message}`));
    }
}

function showAuth(status) {
    document.body.dataset.mode = "auth";
    view?.destroy?.();
    view = null;
    jobs.stop();
    activityBar.stop();
    selection.clear();
    main.replaceChildren(authScreen(status, signedIn));
}

function signedIn(user) {
    session.user = user;
    document.body.dataset.mode = "app";
    selection.clear();
    editor.rerender?.();
    loadPrefs();
    jobs.start();
    activityBar.start();
    if (!started) {
        started = true;
        window.addEventListener("hashchange", route);
    }
    route();
}

async function signOut() {
    try {
        await api("/auth/logout", { method: "POST" });
    } catch {
        /* the cookie is cleared either way */
    }
    location.hash = "#/tracks";
    boot();
}

// A request failed with 401: the session ended (expired, password changed, user removed).
window.addEventListener("overture:unauthorized", () => {
    if (document.body.dataset.mode === "app") boot();
});

// ---- routing --------------------------------------------------------------

function parse() {
    const [path, query = ""] = location.hash.replace(/^#/, "").split("?");
    const parts = path.split("/").filter(Boolean);
    return {
        name: parts[0] || "overview",
        id: parts[1],
        params: new URLSearchParams(query),
    };
}

function route() {
    if (document.body.dataset.mode !== "app") return;
    const carried = carryFilters(location.hash);
    if (carried !== location.hash) history.replaceState(null, "", carried);
    visit(location.hash);
    const { name, id, params } = parse();
    view?.destroy?.();
    const q = name === "tracks" ? params.get("q") : null;
    search.value = q ?? "";
    search.classList.toggle("open", !!q);
    activePage = name === "albums" && params.get("artist") ? "artists" : activeKey(name, id); // an artist's page belongs under Artists
    drawSidebar();
    refreshBadges();

    if (name === "changes" && /^\d+$/.test(id ?? "")) {
        // an old-style link to one changeset: go to the page its status belongs to
        api(`/changesets/${id}`)
            .then((cs) => (location.hash = `#/${bucketOf(cs.status)}?id=${id}`))
            .catch(() => (location.hash = "#/staged"));
    } else if (name === "changes") {
        location.hash = "#/staged";
    } else if (name === "staged" || name === "applied" || name === "undone") {
        const wanted = params.get("id");
        view = changesView(wanted ? Number(wanted) : null, { toast, jobs, bucket: name });
        main.replaceChildren(view.el);
    } else if (name === "suggestions") {
        view = suggestionsView({ toast, jobs });
        main.replaceChildren(view.el);
    } else if (name === "jobs") {
        view = jobsView({ toast });
        main.replaceChildren(view.el);
    } else if (name === "overview") {
        view = overviewView({ toast });
        main.replaceChildren(view.el);
    } else if (name === "match") {
        // an old link to the match page: show the album, with the match dialog over it
        const key = decodeURIComponent(id ?? "");
        history.replaceState(null, "", `#/album/${encodeURIComponent(key)}`);
        route();
        if (session.canWrite) openMatch(key, { toast });
        return;
    } else if (name === "organize") {
        view = organizeView({ toast, selection });
        main.replaceChildren(view.el);
    } else if (name === "audit") {
        view = auditView(id ?? null, { toast, jobs });
        main.replaceChildren(view.el);
    } else if (name === "album") {
        view = albumView(decodeURIComponent(id ?? ""), { toast, selection });
        main.replaceChildren(view.el, editor.el);
    } else if (name === "albums") {
        if (params.get("artist")) {
            view = artistView(toast, params.get("artist"), selection);
            main.replaceChildren(view.el, editor.el); // its songs can be selected and edited
        } else {
            view = albumsView(toast);
            main.replaceChildren(view.el);
        }
    } else if (name === "artists") {
        view = artistsView(toast);
        main.replaceChildren(view.el);
    } else if (name === "directories") {
        view = directoriesView({ path: params.get("path"), sort: params.get("sort") ?? "path", dir: params.get("dir") ?? "asc" }, selection, toast);
        main.replaceChildren(h("div", { class: "pane" }, view.el), editor.el);
    } else if (name === "status" && session.canWrite) {
        view = statusView({ toast, jobs });
        main.replaceChildren(view.el);
    } else if (name === "trash" && session.canWrite) {
        view = trashView({ toast });
        main.replaceChildren(view.el);
    } else if (name === "settings" && id !== "accounts" && session.canWrite) {
        view = settingsView({ toast, ...(SETTINGS_PAGES[id] ?? SETTINGS_PAGES.library) });
        main.replaceChildren(view.el);
    } else if (name === "account" || name === "settings") {
        view = accountView({ toast, onSignOut: signOut });
        main.replaceChildren(view.el);
    } else {
        const albumKey = params.get("album");
        const ids = params.get("ids");
        view = tracksView(
            {
                albumKey,
                q,
                ids,
                selectId: params.get("select") ? Number(params.get("select")) : null,
                sort: params.get("sort") ?? "path",
                dir: params.get("dir") ?? "asc",
            },
            selection,
            toast,
        );
        const chip =
            albumKey || ids
                ? h(
                      "div",
                      { class: "chips" },
                      h(
                          "button",
                          {
                              title: "Show all tracks",
                              onclick: () => (location.hash = "#/tracks"),
                          },
                          "Clear filter ✕",
                      ),
                      albumKey && session.canWrite
                          ? h(
                                "button",
                                {
                                    onclick: () => openMatch(albumKey, { toast }),
                                },
                                "Match on MusicBrainz…",
                            )
                          : null,
                  )
                : null;
        const bar = filterBar({ title: "Songs", onFind: () => inner.reload(), editor: true, covers: true });
        const inner = view;
        view = { ...inner, destroy: () => (bar.destroy(), inner.destroy()) };
        main.replaceChildren(h("div", { class: "pane" }, bar.el, chip, inner.el), editor.el);
    }
}

// ---- header controls ------------------------------------------------------

attachSuggestions(search);
installControls();
clearable(search); // after the suggestion box has been placed in the header

document.addEventListener("keydown", (e) => {
    if (document.body.dataset.mode !== "app") return;
    const typing = e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement;
    if (e.key === "Escape") typing ? e.target.blur() : selection.clear();
    else if (!typing && (e.metaKey || e.ctrlKey) && e.key === "a" && view?.selectAll) {
        e.preventDefault();
        view.selectAll();
    } else if (!typing && e.key === "/") {
        e.preventDefault();
        search.focus();
    } else if (!typing && e.key === "?" && !document.querySelector(".modal-backdrop")) {
        e.preventDefault();
        openShortcuts();
    }
});

boot();
