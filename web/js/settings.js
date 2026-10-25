import { api } from "./api.js";
import { h } from "./dom.js";
import { loadPrefs } from "./prefsload.js";

const SOURCE = {
    saved: "changed here",
    environment: "from environment",
    default: "default",
};

const display = (s) => (Array.isArray(s.value) ? s.value.join("\n") : (s.value ?? ""));

/** Settings an administrator can change; saved ones win over the environment (.env). */
export function settingsView({ toast, groups: shown, title = "Settings" }) {
    const el = h("div", { class: "list page settings" });
    let items = [];
    let edited = {};
    let errors = {};

    function control(s) {
        const change = (value) => {
            edited[s.key] = value;
            save.disabled = false;
        };
        if (s.kind === "bool") {
            return h("input", { type: "checkbox", class: "switch", checked: Boolean(s.value), onchange: (e) => change(e.target.checked) });
        }
        if (s.kind === "choice") {
            return h("select", { onchange: (e) => change(e.target.value) }, ...s.choices.map(([v, l]) => h("option", { value: v, selected: v === s.value }, l)));
        }
        if (s.kind === "lines") {
            return h("textarea", { rows: Math.max(2, (s.value ?? []).length), spellcheck: "false", oninput: (e) => change(e.target.value) }, display(s));
        }
        if (s.kind === "number") {
            return h("input", {
                type: "number",
                value: display(s),
                min: s.minimum ?? undefined,
                step: "any",
                oninput: (e) => change(e.target.value === "" ? "" : Number(e.target.value)),
            });
        }
        if (s.kind === "secret") {
            return h("input", {
                type: "password",
                autocomplete: "new-password",
                placeholder: s.is_set ? "unchanged" : "not set",
                oninput: (e) => change(e.target.value),
            });
        }
        return h("input", { type: "text", value: display(s), spellcheck: "false", oninput: (e) => change(e.target.value) });
    }

    function field(s) {
        const reset =
            s.source === "saved"
                ? h(
                      "button",
                      {
                          class: "link",
                          title: "Go back to the value from the environment or the default",
                          onclick: () => apply({ [s.key]: null }),
                      },
                      "Reset",
                  )
                : null;
        return h(
            "div",
            { class: `setting ${s.kind}` },
            h(
                "div",
                { class: "setting-text" },
                h("label", {}, s.label),
                h("div", { class: "muted help" }, s.help),
                errors[s.key] ? h("div", { class: "s-failed" }, errors[s.key]) : null,
                s.pending_restart ? h("div", { class: "s-failed" }, "Saved, but the running server still uses the old value. Restart Overture to apply it.") : null,
            ),
            h("div", { class: "setting-control" }, control(s), h("div", { class: "muted source" }, SOURCE[s.source], s.restart ? " · applies after a restart" : "", " ", reset)),
        );
    }

    const save = h("button", { class: "primary", disabled: true, onclick: () => apply(edited) }, "Save changes");

    async function apply(values) {
        try {
            items = await api("/settings", { method: "PUT", body: { values } });
            edited = {};
            errors = {};
            toast(items.some((s) => s.pending_restart) ? "Saved. Some changes apply after a restart." : "Saved");
            draw();
            loadPrefs();
        } catch (err) {
            if (err.status === 422 && err.detail && typeof err.detail === "object" && !Array.isArray(err.detail)) {
                errors = err.detail;
                toast("Nothing was saved: fix the marked settings.", true);
                draw();
            } else {
                toast(err.message, true);
            }
        }
    }

    function draw() {
        const groups = shown.filter((g) => items.some((s) => s.group === g));
        el.replaceChildren(
            h("div", { class: "settings-head" }, h("h1", { class: "page-title" }, title), save),
            h(
                "p",
                { class: "muted lede" },
                "Values changed here are saved in Overture's database and win over environment variables and .env. Reset returns a setting to its environment value or default.",
            ),
            ...groups.map((g) => h("section", { class: "panel" }, h("h3", {}, g), ...items.filter((s) => s.group === g).map(field))),
        );
        save.disabled = Object.keys(edited).length === 0;
    }

    api("/settings")
        .then((list) => {
            items = list;
            draw();
        })
        .catch((err) => toast(err.message, true));
    return { el, reload: () => {}, destroy() {} };
}
