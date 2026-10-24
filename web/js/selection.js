/** The set of selected tracks, kept across views so edits can span searches and albums. */
export class Selection {
    #items = new Map();
    #listeners = new Set();

    get size() {
        return this.#items.size;
    }
    get tracks() {
        return [...this.#items.values()];
    }
    has(track) {
        return this.#items.has(track.id);
    }
    on(fn) {
        this.#listeners.add(fn);
        return () => this.#listeners.delete(fn);
    }

    #emit() {
        this.#listeners.forEach((fn) => fn());
    }

    /** The tracks' data changed in place (after an edit): let everything showing them redraw. */
    refresh() {
        this.#emit();
    }
    replace(tracks) {
        this.#items = new Map(tracks.map((t) => [t.id, t]));
        this.#emit();
    }
    add(tracks) {
        tracks.forEach((t) => this.#items.set(t.id, t));
        this.#emit();
    }
    toggle(track) {
        if (!this.#items.delete(track.id)) this.#items.set(track.id, track);
        this.#emit();
    }
    clear() {
        if (this.#items.size) this.replace([]);
    }
}
