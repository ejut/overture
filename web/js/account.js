import { api } from "./api.js";
import { h } from "./dom.js";
import { confirmDialog, promptDialog } from "./confirm.js";
import { session } from "./session.js";

/** Your account, and (for administrators) user management. */
export function accountView({ toast, onSignOut }) {
    const el = h("div", { class: "list page" });

    async function render() {
        const sections = [h("h1", { class: "page-title" }, "Accounts")];
        const me = h("section", { class: "panel" }, h("h3", {}, `${session.user.username} `, h("span", { class: "badge" }, session.user.role)));
        sections.push(me);
        if (!session.authEnabled) {
            me.append(h("div", { class: "muted" }, "Authentication is disabled: everyone who can reach this server is an administrator."));
        } else {
            me.append(passwordForm(), h("div", { class: "row" }, h("button", { onclick: onSignOut }, "Sign out")));
            if (session.canWrite) sections.push(await usersSection());
        }
        el.replaceChildren(...sections);
    }

    function passwordForm() {
        const cur = h("input", {
            type: "password",
            placeholder: "Current password",
            autocomplete: "current-password",
            required: true,
        });
        const next = h("input", {
            type: "password",
            placeholder: "New password (8+ characters)",
            autocomplete: "new-password",
            required: true,
        });
        const err = h("div", { class: "err" });
        const form = h("form", { class: "inline" }, h("strong", {}, "Change password"), cur, next, h("button", { type: "submit" }, "Change"), err);
        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            err.textContent = "";
            try {
                await api("/auth/password", {
                    method: "POST",
                    body: { current_password: cur.value, new_password: next.value },
                });
                cur.value = next.value = "";
                toast("Password changed; your other sessions were signed out");
            } catch (ex) {
                err.textContent = ex.message;
            }
        });
        return form;
    }

    async function usersSection() {
        const users = await api("/users");
        const act = (fn) => async () => {
            try {
                await fn();
                render();
            } catch (ex) {
                toast(ex.message, true);
            }
        };
        const rows = users.map((u) => {
            const self = u.username === session.user.username;
            const role = h(
                "select",
                {
                    onchange: act(() =>
                        api(`/users/${u.id}`, {
                            method: "PATCH",
                            body: { role: role.value },
                        }),
                    ),
                },
                ...["admin", "viewer"].map((r) => h("option", { value: r, selected: r === u.role }, r)),
            );
            return h(
                "tr",
                {},
                h("td", {}, u.username, self ? " (you)" : ""),
                h("td", {}, role),
                h(
                    "td",
                    {},
                    h(
                        "button",
                        {
                            onclick: act(async () => {
                                const pw = await promptDialog({
                                    title: "Reset password",
                                    message: `Choose a new password for ${u.username}. They will be signed out everywhere.`,
                                    label: "New password",
                                    type: "password",
                                    confirmLabel: "Reset password",
                                    minLength: 8,
                                });
                                if (pw)
                                    await api(`/users/${u.id}`, {
                                        method: "PATCH",
                                        body: { password: pw },
                                    });
                            }),
                        },
                        "Reset password",
                    ),
                    " ",
                    self
                        ? null
                        : h(
                              "button",
                              {
                                  class: "danger",
                                  onclick: act(async () => {
                                      if (await confirmDialog({ title: "Delete user?", message: `${u.username} will no longer be able to sign in.`, confirmLabel: "Delete user", danger: true }))
                                          await api(`/users/${u.id}`, { method: "DELETE" });
                                  }),
                              },
                              "Delete",
                          ),
                ),
            );
        });

        const name = h("input", {
            placeholder: "Username",
            autocomplete: "off",
            required: true,
        });
        const pw = h("input", {
            type: "password",
            placeholder: "Password (8+)",
            autocomplete: "new-password",
            required: true,
        });
        const role = h("select", {}, h("option", { value: "viewer" }, "viewer"), h("option", { value: "admin" }, "admin"));
        const err = h("div", { class: "err" });
        const add = h("form", { class: "inline add-user" }, name, pw, role, h("button", { type: "submit" }, "Add user"), err);
        add.addEventListener("submit", async (e) => {
            e.preventDefault();
            err.textContent = "";
            try {
                await api("/users", {
                    method: "POST",
                    body: { username: name.value, password: pw.value, role: role.value },
                });
                render();
            } catch (ex) {
                err.textContent = ex.message;
            }
        });

        return h(
            "section",
            { class: "panel" },
            h("h3", {}, "Users ", h("span", { class: "muted" }, "viewers can browse; admins can also edit and scan")),
            h(
                "table",
                { class: "grid" },
                h("colgroup", {}, h("col", { style: "width:40%" }), h("col", { style: "width:20%" }), h("col")),
                h("thead", {}, h("tr", {}, h("th", {}, "User"), h("th", {}, "Role"), h("th", {}, ""))),
                h("tbody", {}, ...rows),
            ),
            add,
        );
    }

    render().catch((ex) => toast(ex.message, true));
    return { el, reload: render, destroy() {} };
}
