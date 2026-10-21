import { h } from "./dom.js";
import { icon } from "./icons.js";
import { openModal } from "./modal.js";

/**
 * Ask before something that is hard to undo. Resolves true when confirmed, false when cancelled
 * (button, Escape, click outside). A `danger` dialog starts with Cancel focused.
 */
export function confirmDialog({ title, message, detail = null, confirmLabel = "Confirm", danger = false }) {
    return ask({ title, danger, confirmLabel, content: [h("p", { class: "confirm-message" }, message), detail ? h("p", { class: "muted confirm-detail" }, detail) : null] }).then((r) => r !== null);
}

/** Ask for one line of text (a new password, say). Resolves with the text, or null when cancelled. */
export function promptDialog({ title, message, label, type = "text", confirmLabel = "Save", minLength = 0 }) {
    const input = h("input", { type, autocomplete: type === "password" ? "new-password" : "off", spellcheck: "false", "aria-label": label });
    const error = h("div", { class: "err" });
    return ask({
        title,
        confirmLabel,
        content: [h("p", { class: "confirm-message" }, message), h("label", { class: "tool-field" }, h("span", { class: "tool-label" }, label), input), error],
        focus: input,
        accept: () => {
            if (input.value.length < minLength) {
                error.textContent = `Use at least ${minLength} characters.`;
                return false;
            }
            return input.value;
        },
    });
}

function ask({ title, content, confirmLabel, danger = false, focus = null, accept = () => true }) {
    return new Promise((resolve) => {
        let answer = null;
        const modal = openModal({ title, small: true, onClose: () => resolve(answer) });
        const cancel = h("button", { onclick: () => modal.close() }, "Cancel");
        const ok = h("button", { class: danger ? "danger-fill" : "primary" }, confirmLabel);
        const submit = () => {
            const value = accept();
            if (value === false) return;
            answer = value;
            modal.close();
        };
        ok.addEventListener("click", submit);
        modal.body.addEventListener("keydown", (e) => e.key === "Enter" && e.target.tagName === "INPUT" && submit());
        modal.body.append(
            h("div", { class: `confirm-body${danger ? " danger" : ""}` }, h("div", { class: "confirm-icon" }, icon(danger ? "trash" : "gear")), h("div", {}, ...content.filter(Boolean))),
        );
        modal.footer.append(h("span", { class: "spacer" }), cancel, ok);
        (focus ?? (danger ? cancel : ok)).focus();
    });
}
