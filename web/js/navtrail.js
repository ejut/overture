/**
 * The pages visited in this tab, newest last, for the Back button in the header. It is a trail of addresses
 * (not the browser's history), so it also works after addresses were changed in place.
 */
const trail = [];
const forward = []; // pages left by going back, newest last
let moving = false; // the next visit comes from Back or Forward
const listeners = new Set();
const LIMIT = 60;

/** Note that `hash` is now showing. */
export function visit(hash = location.hash) {
    if (!moving) forward.length = 0; // going somewhere new forgets the pages you went back from
    moving = false;
    if (trail.at(-1) !== hash) {
        trail.push(hash);
        if (trail.length > LIMIT) trail.shift();
    }
    listeners.forEach((fn) => fn());
}

export const canGoBack = () => trail.length > 1;
export const canGoForward = () => forward.length > 0;

/** Go to the page before this one. */
export function goBack() {
    if (!canGoBack()) return;
    forward.push(trail.pop());
    const previous = trail.pop();
    moving = true;
    if (previous === location.hash) visit(previous);
    else location.hash = previous; // the router notes it again
}

/** Go to the page you came back from. */
export function goForward() {
    const next = forward.pop();
    if (next === undefined) return;
    moving = true;
    if (next === location.hash) visit(next);
    else location.hash = next;
}

export const onTrail = (fn) => listeners.add(fn);
