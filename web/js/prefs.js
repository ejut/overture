/**
 * Server-side choices the UI words itself by. `id3` is the ID3 version setting: with 2.3 the tag
 * holds a year, otherwise a full date, so the field is called Year or Date to match.
 * (Pure, so the helpers in logic.js stay testable; loading it is prefsload.js.)
 */
export const prefs = { id3: "keep" };

export const dateLabel = () => (prefs.id3 === "2.3" ? "Year" : "Date");
