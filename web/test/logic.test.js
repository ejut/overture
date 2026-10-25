import test from "node:test";
import assert from "node:assert/strict";
import { FIELDS, buildPatches, commonValue, describeValue, extension, formatValue, parseValue, rangeBetween, trackLabel } from "../js/logic.js";

const f = (key) => FIELDS.find((x) => x.key === key);
const track = (path, tags) => ({
    path,
    tags: { artists: [], genres: [], album_artists: [], ...tags },
});

test("commonValue reports shared and mixed values", () => {
    const a = track("/a", { title: "X", genres: ["Rock", "Pop"] });
    const b = track("/b", { title: "X", genres: ["Rock"] });
    assert.deepEqual(commonValue([a, b], f("title")), { same: true, value: "X" });
    assert.deepEqual(commonValue([a, b], f("genres")), {
        same: false,
        value: "",
    });
    assert.deepEqual(commonValue([a], f("genres")), {
        same: true,
        value: "Rock; Pop",
    });
});

test("list fields split on semicolons and ignore blanks", () => {
    assert.deepEqual(parseValue(f("artists"), "A; B ;; C, D"), ["A", "B", "C, D"]);
    assert.equal(parseValue(f("title"), "  hi "), "hi");
});

test("buildPatches sets, clears and leaves untouched fields out", () => {
    const tracks = [track("/a", {}), track("/b", {})];
    const patches = buildPatches(tracks, {
        album: { text: "LP" },
        genres: { text: "Rock; Jazz" },
        date: { clear: true },
        title: { text: "   " },
    });
    assert.equal(patches.length, 2);
    assert.deepEqual(patches[0], {
        path: "/a",
        set: { album: "LP", genres: ["Rock", "Jazz"] },
        clear: ["title", "date"].sort((x, y) => FIELDS.findIndex((q) => q.key === x) - FIELDS.findIndex((q) => q.key === y)),
    });
    patches[0].set.album = "changed";
    assert.equal(patches[1].set.album, "LP", "patches must not share objects");
});

test("rangeBetween is inclusive and order independent", () => {
    assert.deepEqual(rangeBetween(2, 4), [2, 3, 4]);
    assert.deepEqual(rangeBetween(4, 2), [2, 3, 4]);
    assert.deepEqual(rangeBetween(3, 3), [3]);
});

test("small formatters", () => {
    assert.equal(extension("/m/A/Song.FLAC"), "flac");
    assert.equal(extension("/m/.hidden"), "");
    assert.equal(trackLabel({ track_number: 3, disc_number: 2 }), "2-3");
    assert.equal(trackLabel({ track_number: null }), "");
    assert.equal(describeValue(null), "∅");
    assert.equal(describeValue(["a", "b"]), "a; b");
});

test("cover edits become patches", () => {
    const tracks = [track("/a", {})];
    assert.deepEqual(buildPatches(tracks, { cover: { sha: "ab".repeat(20) } })[0].set, { cover: "ab".repeat(20) });
    assert.deepEqual(buildPatches(tracks, { cover: { clear: true } })[0].clear, ["cover"]);
    assert.deepEqual(buildPatches(tracks, {})[0], {
        path: "/a",
        set: {},
        clear: [],
    });
});

test("compilation is a yes/no field", () => {
    const comp = FIELDS.find((x) => x.key === "compilation");
    assert.equal(formatValue(comp, true), "yes");
    assert.equal(formatValue(comp, null), "");
    assert.equal(parseValue(comp, "Yes"), true);
    assert.equal(parseValue(comp, "no"), false);
});

import { moveColumn, resolveLayout, setVisible, setWidth } from "../js/columns.js";

const defs = [
    { id: "a", width: 100 },
    { id: "b", width: 100 },
    { id: "c", width: 100, hidden: true },
];

test("resolveLayout uses defaults, honours saved order, drops unknown and appends new columns", () => {
    assert.deepEqual(
        resolveLayout(defs, null).map((c) => [c.id, c.visible]),
        [
            ["a", true],
            ["b", true],
            ["c", false],
        ],
    );
    const saved = [
        { id: "c", width: 150, visible: true },
        { id: "gone", width: 90, visible: true },
        { id: "a", width: 20, visible: false },
    ];
    assert.deepEqual(resolveLayout(defs, saved), [
        { id: "c", width: 150, visible: true },
        { id: "a", width: 40, visible: false },
        { id: "b", width: 100, visible: true },
    ]);
    assert.equal(resolveLayout(defs, [{ id: "a", width: 100, visible: false }]).filter((c) => c.visible).length, 1);
});

test("moveColumn, setVisible and setWidth", () => {
    const l = resolveLayout(defs, null);
    assert.deepEqual(
        moveColumn(l, "a", null).map((c) => c.id),
        ["b", "c", "a"],
    );
    assert.deepEqual(
        moveColumn(l, "c", "a").map((c) => c.id),
        ["c", "a", "b"],
    );
    const one = setVisible(setVisible(l, "a", false), "b", false);
    assert.equal(one.filter((c) => c.visible).length, 1);
    assert.equal(setWidth(l, "a", 5)[0].width, 40);
});

import { formatAdded, formatLength } from "../js/logic.js";

test("formatLength and formatAdded", () => {
    assert.equal(formatLength(null), "");
    assert.equal(formatLength(59.6), "1:00");
    assert.equal(formatLength(245), "4:05");
    assert.equal(formatLength(3725), "1:02:05");
    assert.equal(formatAdded(null), "");
    assert.match(formatAdded(Date.UTC(2026, 9, 19, 12) * 1e6), /^2026-10-(19|18|20)$/);
});

test("sidebar: admin-only entries and empty categories are hidden from viewers", async () => {
    const { visibleNav, activeKey } = await import("../js/nav.js");
    const admin = visibleNav(true).map((e) => e.key);
    assert.deepEqual(admin, ["overview", "library", "tools", "changes", "system", "settings"]);
    const viewer = visibleNav(false);
    assert.deepEqual(
        viewer.find((e) => e.key === "system").items.map((i) => i.key),
        ["jobs"],
    );
    assert.deepEqual(
        viewer.find((e) => e.key === "settings").items.map((i) => i.key),
        ["settings/appearance", "settings/accounts"],
    );
    assert.deepEqual(
        viewer.find((e) => e.key === "changes").items.map((i) => i.key),
        ["staged", "applied", "undone"],
    );
    assert.equal(activeKey("changes"), "staged");
    assert.equal(activeKey("album"), "albums");
    assert.equal(activeKey("match"), "suggestions");
    assert.equal(activeKey("account"), "settings/accounts");
    assert.equal(activeKey("settings", "safety"), "settings/safety");
    assert.equal(activeKey("settings"), "settings/library");
});

test("middle truncation keeps the ending visible", async () => {
    const { splitMiddle, splitPathMiddle } = await import("../js/logic.js");
    assert.deepEqual(splitMiddle("short.mp3"), ["short.mp3", ""]);
    const [head, tail] = splitMiddle("10 My People Need A Second Line (feat. James Andrews).mp3");
    assert.equal(head + tail, "10 My People Need A Second Line (feat. James Andrews).mp3");
    assert.ok(tail.endsWith(".mp3"));
    const dir = "/music/Dr John And The Lower 911/City That Care Forgot";
    const [h2, t2] = splitPathMiddle(dir);
    assert.equal(h2 + t2, dir);
    assert.ok(t2.endsWith("Care Forgot"));
});

test("directory tree: roots on top, counts include subfolders, outside folders stand alone", async () => {
    const { buildTree, ancestors } = await import("../js/logic.js");
    const tree = buildTree(
        ["/music"],
        [
            { path: "/music/B/LP", tracks: 2 },
            { path: "/music/A/LP", tracks: 3 },
            { path: "/music/A", tracks: 1 },
            { path: "/elsewhere/x", tracks: 4 },
        ],
    );
    assert.deepEqual(
        tree.map((n) => [n.name, n.count]),
        [
            ["music", 6],
            ["x", 4],
        ],
    );
    const music = tree[0];
    assert.deepEqual(
        music.children.map((c) => [c.name, c.own, c.count]),
        [
            ["A", 1, 4],
            ["B", 0, 2],
        ],
    );
    assert.equal(music.children[0].children[0].path, "/music/A/LP");
    assert.deepEqual(ancestors("/music/A/LP"), ["/music", "/music/A"]);
});

test("changesets are grouped by status; partial counts as applied", async () => {
    const { bucketOf } = await import("../js/logic.js");
    assert.deepEqual(["staged", "applied", "partial", "undone"].map(bucketOf), ["staged", "applied", "applied", "undone"]);
});

test("paths are shown without their library folder", async () => {
    const { loadRoots, relativePath } = await import("../js/roots.js");
    globalThis.fetch = async () => ({ ok: true, status: 200, json: async () => ["/music", "/music/jazz"], text: async () => "" });
    await loadRoots();
    assert.equal(relativePath("/music/Band/LP"), "Band/LP");
    assert.equal(relativePath("/music/jazz/Evans/Waltz"), "Evans/Waltz"); // the longest root wins
    assert.equal(relativePath("/music"), "");
    assert.equal(relativePath("/musical/x"), "/musical/x"); // a sibling that merely starts the same
    assert.equal(relativePath("/elsewhere/x"), "/elsewhere/x");
});

test("list filters live in the hash and replace each other cleanly", async () => {
    const { readFilters, filterQuery, hashWith, withFilters } = await import("../js/filterbar.js");
    globalThis.location = { hash: "#/tracks?find=bea" };
    const f = readFilters("#/tracks?sort=title&missing=genre,date&audit=whitespace");
    assert.deepEqual(f, { missing: ["genre", "date"], audit: ["whitespace"] });
    assert.deepEqual(readFilters("#/tracks"), { missing: [], audit: [] });
    assert.deepEqual(filterQuery({ missing: [], audit: ["a", "b"] }), { missing: undefined, audit: "a,b", find: "bea" });
    assert.equal(hashWith("#/tracks?sort=title&select=5&missing=genre", { missing: [], audit: ["whitespace"] }), "#/tracks?sort=title&audit=whitespace");
    assert.equal(hashWith("#/artists", { missing: ["date"], audit: [] }), "#/artists?missing=date");
    assert.equal(hashWith("#/artists?missing=date", { missing: [], audit: [] }), "#/artists");
    assert.equal(withFilters(new URLSearchParams({ path: "/m" }), { missing: ["genre"], audit: [] }).toString(), "path=%2Fm&missing=genre&find=bea");
});

test("remembered filters follow you to other browsing pages", async () => {
    const { carryFilters, readFilters } = await import("../js/filterbar.js");
    globalThis.location = { hash: "#/artists" };
    assert.equal(carryFilters("#/albums"), "#/albums"); // nothing chosen yet
    carryFilters("#/artists?missing=genre"); // arriving with a filter in the link
    assert.equal(carryFilters("#/albums?artist=x"), "#/albums?artist=x&missing=genre");
    assert.equal(carryFilters("#/tracks"), "#/tracks?missing=genre");
    assert.equal(carryFilters("#/tracks?audit=whitespace"), "#/tracks?audit=whitespace");
    assert.equal(carryFilters("#/album/abc"), "#/album/abc"); // not a browsing list
    assert.equal(carryFilters("#/staged"), "#/staged");
    assert.deepEqual(readFilters("#/tracks"), { missing: [], audit: [] });
});

test("search suggestions link to the artist, album or song", async () => {
    const { suggestionHref, searchHref } = await import("../js/suggest.js");
    assert.equal(suggestionHref("artists", { artist_key: "the beatles" }), "#/albums?artist=the%20beatles");
    assert.equal(suggestionHref("albums", { album_key: "a|b" }), "#/album/a%7Cb");
    assert.equal(suggestionHref("songs", { album_key: "a|b", id: 7 }), "#/tracks?album=a%7Cb&sort=track&select=7");
    assert.equal(searchHref("  ok computer "), "#/tracks?q=ok%20computer");
    assert.equal(searchHref("  "), "#/tracks");
});

test("value suggestions complete the part of a list being typed", async () => {
    const { currentPart, withValue, suggestsValues } = await import("../js/values.js");
    const text = "Rock; Ja";
    assert.equal(currentPart(text, text.length, true).typed, "Ja");
    assert.equal(withValue(text, text.length, true, "Jazz"), "Rock; Jazz");
    assert.equal(withValue("Ro; Pop", 2, true, "Rock"), "Rock; Pop"); // cursor in the first part
    assert.equal(withValue("Ro", 2, true, "Rock"), "Rock");
    assert.equal(withValue("Alb", 3, false, "Album; With Semicolon"), "Album; With Semicolon");
    assert.ok(suggestsValues(f("genres")) && suggestsValues(f("compilation")) && !suggestsValues(f("title")));
});

test("the selection can be matched on MusicBrainz only when it is one named album", async () => {
    const { matchTarget } = await import("../js/logic.js");
    const t = (album_key, album = "LP") => ({ album_key, album });
    assert.deepEqual(matchTarget([t("a|lp"), t("a|lp")]), { key: "a|lp" });
    assert.match(matchTarget([t("a|lp"), t("b|x")]).reason, /different albums/);
    assert.match(matchTarget([t("a|", "")]).reason, /no album/);
    assert.ok(matchTarget([]).reason);
});
