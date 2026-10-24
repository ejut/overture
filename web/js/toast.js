import { h } from "./dom.js";
import { icon } from "./icons.js";

const MAX = 4; // toasts on screen at once; the oldest make room
const SHOW_MS = { ok: 5000, error: 12000 };

let stack = null;

function container() {
    if (!stack?.isConnected) {
        stack = h("div", { id: "toasts", role: "status", "aria-live": "polite" });
        document.body.append(stack);
    }
    return stack;
}

function dismiss(node) {
    if (node.dataset.leaving) return;
    node.dataset.leaving = "1";
    clearTimeout(node._timer);
    node.classList.add("leaving");
    setTimeout(() => node.remove(), 180);
}

/**
 * A message that slides in at the bottom right and goes away on its own (errors stay longer).
 * Hovering pauses the timer, the ✕ closes it, and the same message shown again refreshes the
 * one already on screen with a count instead of stacking up.
 */
export function toast(text, isError = false) {
    const box = container();
    const kind = isError ? "error" : "ok";
    const same = [...box.children].find((n) => n.dataset.text === text && n.dataset.kind === kind && !n.dataset.leaving);
    if (same) {
        const n = Number(same.dataset.count || 1) + 1;
        same.dataset.count = String(n);
        same.querySelector(".toast-count").textContent = `×${n}`;
        same.querySelector(".toast-count").hidden = false;
        arm(same, SHOW_MS[kind]);
        return;
    }
    const node = h(
        "div",
        { class: `toast ${kind}`, "data-text": text, "data-kind": kind },
        h("span", { class: "toast-icon" }, icon(isError ? "alert" : "check")),
        h("span", { class: "toast-text" }, text),
        h("span", { class: "toast-count", hidden: true }),
        h("button", { class: "toast-x", "aria-label": "Dismiss", title: "Dismiss", onclick: () => dismiss(node) }, icon("close")),
        h("span", { class: "toast-timer" }),
    );
    node.addEventListener("mouseenter", () => pause(node));
    node.addEventListener("mouseleave", () => arm(node, node._left ?? 2000));
    box.append(node);
    while ([...box.children].filter((n) => !n.dataset.leaving).length > MAX) dismiss(box.firstElementChild);
    arm(node, SHOW_MS[kind]);
}

function arm(node, ms) {
    clearTimeout(node._timer);
    node._until = Date.now() + ms;
    node._left = ms;
    const bar = node.querySelector(".toast-timer");
    bar.style.transition = "none";
    bar.style.transform = "scaleX(1)";
    void bar.offsetWidth; // restart the countdown bar
    bar.style.transition = `transform ${ms}ms linear`;
    bar.style.transform = "scaleX(0)";
    node._timer = setTimeout(() => dismiss(node), ms);
}

function pause(node) {
    clearTimeout(node._timer);
    node._left = Math.max(1500, node._until - Date.now());
    const bar = node.querySelector(".toast-timer");
    bar.style.transition = "none";
    bar.style.transform = `scaleX(${Math.min(1, (node._until - Date.now()) / (node.dataset.kind === "error" ? SHOW_MS.error : SHOW_MS.ok))})`;
}
