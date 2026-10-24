/**
 * The pages visited in this tab, newest last, for the Back button in the header. It is a trail of addresses
 * (not the browser's history), so it also works after addresses were changed in place.
 */
const trail = [];
const listeners = new Set();
const LIMIT = 60;

/** Note that `hash` is now showing. */
export function visit(hash = location.hash) {
    if (trail.at(-1) !== hash) {
        trail.push(hash);
        if (trail.length > LIMIT) trail.shift();
    }
    listeners.forEach((fn) => fn());
}

export const canGoBack = () => trail.length > 1;

/** Go to the page before this one. */
export function goBack() {
    if (!canGoBack()) return;
    trail.pop();
    const previous = trail.pop();
    if (previous === location.hash) visit(previous);
    else location.hash = previous; // the router notes it again
}

export const onTrail = (fn) => listeners.add(fn);
