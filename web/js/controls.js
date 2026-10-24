import { h } from "./dom.js";
import { icon } from "./icons.js";

/**
 * Form controls drawn by the app instead of the browser, applied to the whole page as elements appear:
 *  - <select> becomes a button with a styled drop-down list (the <select> stays in the page, hidden, so
 *    `.value` and `change` events work as before);
 *  - <input type=number> loses its spinner for − / + buttons;
 *  - `title` tooltips are shown as a small themed bubble.
 */

// ---- drop-down lists -------------------------------------------------------------------------

let openMenu = null;

function closeMenu() {
    if (!openMenu) return;
    openMenu.menu.remove();
    openMenu.button.setAttribute("aria-expanded", "false");
    document.removeEventListener("mousedown", openMenu.outside, true);
    document.removeEventListener("keydown", openMenu.keys, true);
    window.removeEventListener("resize", closeMenu);
    openMenu = null;
}

function enhanceSelect(select) {
    if (select.dataset.dd || select.multiple || select.size > 1) return;
    select.dataset.dd = "1";
    const label = h("span", { class: "dd-label" });
    const button = h("button", { type: "button", class: "dd-button", "aria-haspopup": "listbox", "aria-expanded": "false" }, label, h("span", { class: "dd-chevron" }, icon("chevron")));
    const wrap = h("span", { class: "dd" });
    select.replaceWith(wrap);
    wrap.append(select, button);
    select.classList.add("dd-native");
    select.tabIndex = -1;

    const options = () => [...select.options];
    const sync = () => {
        button.disabled = select.disabled;
        label.textContent = select.selectedOptions[0]?.textContent ?? "";
        label.classList.toggle("placeholder", !select.value);
    };
    sync();
    select.addEventListener("change", sync);
    new MutationObserver(sync).observe(select, { childList: true, subtree: true, attributes: true, characterData: true });

    function choose(option) {
        if (select.value !== option.value) {
            select.value = option.value;
            select.dispatchEvent(new Event("input", { bubbles: true }));
            select.dispatchEvent(new Event("change", { bubbles: true }));
        }
        closeMenu();
        button.focus();
    }

    function open() {
        if (openMenu?.button === button) return closeMenu();
        closeMenu();
        sync();
        const items = options().map((o) =>
            h(
                "div",
                { class: `dd-item${o.selected ? " on" : ""}${o.disabled ? " off" : ""}`, role: "option", "aria-selected": String(o.selected), onclick: () => !o.disabled && choose(o) },
                o.textContent,
            ),
        );
        const menu = h("div", { class: "dd-menu", role: "listbox" }, ...items);
        const box = button.getBoundingClientRect();
        document.body.append(menu);
        menu.style.minWidth = `${box.width}px`;
        const room = window.innerHeight - box.bottom - 12;
        const above = room < Math.min(menu.offsetHeight, 200) && box.top > room;
        menu.style.maxHeight = `${Math.max(120, above ? box.top - 12 : room)}px`;
        menu.style.left = `${Math.min(box.left, window.innerWidth - menu.offsetWidth - 8)}px`;
        menu.style[above ? "bottom" : "top"] = above ? `${window.innerHeight - box.top + 4}px` : `${box.bottom + 4}px`;
        let at = Math.max(0, select.selectedIndex);
        const mark = () => {
            items.forEach((n, i) => n.classList.toggle("hot", i === at));
            items[at]?.scrollIntoView({ block: "nearest" });
        };
        mark();
        items.forEach((n, i) => n.addEventListener("mousemove", () => ((at = i), mark())));
        const outside = (e) => !menu.contains(e.target) && !button.contains(e.target) && closeMenu();
        const keys = (e) => {
            const move = { ArrowDown: 1, ArrowUp: -1 }[e.key];
            if (move) at = (at + move + items.length) % items.length;
            else if (e.key === "Home") at = 0;
            else if (e.key === "End") at = items.length - 1;
            else if (e.key === "Enter" || e.key === " ") {
                const o = options()[at];
                if (o && !o.disabled) choose(o);
            } else if (e.key === "Escape" || e.key === "Tab") closeMenu();
            else if (e.key.length === 1) {
                const next = options().findIndex((o, i) => i > at && o.textContent.toLowerCase().startsWith(e.key.toLowerCase()));
                if (next >= 0) at = next;
            } else return;
            e.preventDefault();
            e.stopPropagation();
            mark();
        };
        document.addEventListener("mousedown", outside, true);
        document.addEventListener("keydown", keys, true);
        window.addEventListener("resize", closeMenu);
        button.setAttribute("aria-expanded", "true");
        openMenu = { menu, button, outside, keys };
    }
    button.addEventListener("click", open);
}

// ---- number steppers -------------------------------------------------------------------------

function enhanceNumber(input) {
    if (input.dataset.stepper) return;
    input.dataset.stepper = "1";
    const step = (dir) => () => {
        if (input.disabled || input.readOnly) return;
        // stepUp()/stepDown() throw for step="any", which the settings use: do the arithmetic here
        const size = Number(input.step) > 0 ? Number(input.step) : 1;
        const min = input.min === "" ? -Infinity : Number(input.min);
        const max = input.max === "" ? Infinity : Number(input.max);
        const now = Number(input.value);
        let next = (Number.isFinite(now) && input.value !== "" ? now : Number.isFinite(min) ? min - dir * size : 0) + dir * size;
        next = Math.min(max, Math.max(min, next));
        input.value = String(Math.round(next * 1e9) / 1e9);
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
    };
    const press = (label, dir) => {
        const b = h("button", { type: "button", class: "step-button", tabindex: "-1", "aria-label": label, onclick: step(dir) }, dir > 0 ? "+" : "−");
        b.addEventListener("mousedown", (e) => e.preventDefault());
        return b;
    };
    const wrap = h("span", { class: "stepper" });
    input.replaceWith(wrap);
    wrap.append(press("Decrease", -1), input, press("Increase", 1));
}

// ---- tooltips --------------------------------------------------------------------------------

const tip = h("div", { id: "tip", role: "tooltip", hidden: true });
let tipTimer;
let tipFor = null;

function hideTip() {
    clearTimeout(tipTimer);
    tip.hidden = true;
    tipFor = null;
}

function showTip(el, text) {
    tip.textContent = text;
    tip.hidden = false;
    tip.style.left = tip.style.top = "0px";
    const box = el.getBoundingClientRect();
    const w = tip.offsetWidth;
    const hgt = tip.offsetHeight;
    const below = box.bottom + hgt + 12 < window.innerHeight;
    tip.style.top = `${below ? box.bottom + 8 : box.top - hgt - 8}px`;
    tip.style.left = `${Math.max(8, Math.min(window.innerWidth - w - 8, box.left + box.width / 2 - w / 2))}px`;
}

function onOver(e) {
    const el = e.target instanceof Element ? e.target.closest("[title], [data-tip]") : null;
    if (!el || el === tipFor) return;
    hideTip();
    const text = el.getAttribute("title") || el.dataset.tip;
    if (!text) return;
    if (el.hasAttribute("title")) {
        // keep the text for assistive tech, but stop the browser showing its own bubble
        if (!el.hasAttribute("aria-label") && !el.textContent.trim()) el.setAttribute("aria-label", text);
        el.dataset.tip = text;
        el.removeAttribute("title");
    }
    tipFor = el;
    tipTimer = setTimeout(() => el.isConnected && showTip(el, text), 450);
}

// ---- wiring ----------------------------------------------------------------------------------

function enhance(root) {
    if (!(root instanceof Element)) return;
    const all = [...(root.matches?.("select, input[type=number]") ? [root] : []), ...root.querySelectorAll("select, input[type=number]")];
    for (const el of all) el.tagName === "SELECT" ? enhanceSelect(el) : enhanceNumber(el);
}

export function installControls() {
    if (typeof document === "undefined") return;
    document.body.append(tip);
    enhance(document.body);
    new MutationObserver((records) => records.forEach((r) => r.addedNodes.forEach(enhance))).observe(document.body, { childList: true, subtree: true });
    document.addEventListener("mouseover", onOver);
    document.addEventListener("mouseout", (e) => e.target instanceof Element && e.target.closest("[data-tip]") === tipFor && hideTip());
    document.addEventListener("mousedown", hideTip, true);
    document.addEventListener("keydown", hideTip, true);
    window.addEventListener("scroll", hideTip, true);
}
