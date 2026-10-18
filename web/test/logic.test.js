import test from "node:test";
import assert from "node:assert/strict";
import {
  FIELDS, buildPatches, commonValue, describeValue, extension, formatValue, parseValue, rangeBetween, trackLabel,
} from "../js/logic.js";

const f = (key) => FIELDS.find((x) => x.key === key);
const track = (path, tags) => ({ path, tags: { artists: [], genres: [], album_artists: [], ...tags } });

test("commonValue reports shared and mixed values", () => {
  const a = track("/a", { title: "X", genres: ["Rock", "Pop"] });
  const b = track("/b", { title: "X", genres: ["Rock"] });
  assert.deepEqual(commonValue([a, b], f("title")), { same: true, value: "X" });
  assert.deepEqual(commonValue([a, b], f("genres")), { same: false, value: "" });
  assert.deepEqual(commonValue([a], f("genres")), { same: true, value: "Rock; Pop" });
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
  assert.deepEqual(buildPatches(tracks, {})[0], { path: "/a", set: {}, clear: [] });
});

test("compilation is a yes/no field", () => {
  const comp = FIELDS.find((x) => x.key === "compilation");
  assert.equal(formatValue(comp, true), "yes");
  assert.equal(formatValue(comp, null), "");
  assert.equal(parseValue(comp, "Yes"), true);
  assert.equal(parseValue(comp, "no"), false);
});
