import { api } from "./api.js";
import { h } from "./dom.js";
import { confirmDialog, promptDialog } from "./confirm.js";
import { session } from "./session.js";

/** Your account, and (for administrators) user management. */
export function accountView({ toast, onSignOut }) {
    const el = h("div", { class: "list page" });

    async function render() {
        const sections = [h("h1", { class: "page-title" }, "Accounts")];
        const me = h(
            "section",
            { class: "panel acct" },
            h(
                "div",
                { class: "acct-head" },
                h("div", {}, h("div", { class: "acct-name" }, session.user.username), h("div", { class: "muted" }, "Signed in")),
                h("span", { class: `role-pill r-${session.user.role}` }, session.user.role),
                h("span", { class: "spacer" }),
                session.authEnabled ? h("button", { onclick: onSignOut }, "Sign out") : null,
            ),
        );
        sections.push(me);
        if (!session.authEnabled) {
            me.append(h("div", { class: "muted" }, "Authentication is disabled: everyone who can reach this server is an administrator."));
        } else {
            me.append(passwordForm());
            if (session.canWrite) sections.push(await usersSection());
        }
        el.replaceChildren(...sections);
    }

    const field = (label, input) => h("label", { class: "tool-field acct-field" }, h("span", { class: "tool-label" }, label), input);

    function passwordForm() {
        const cur = h("input", { type: "password", autocomplete: "current-password", required: true });
        const next = h("input", { type: "password", autocomplete: "new-password", required: true, minlength: "8" });
        const err = h("div", { class: "err" });
        const form = h(
            "form",
            { class: "acct-form" },
            h("h3", {}, "Change password"),
            h("div", { class: "acct-fields" }, field("Current password", cur), field("New password", next), h("button", { type: "submit", class: "primary" }, "Change password")),
            h("div", { class: "muted acct-note" }, "At least 8 characters. Your other sessions are signed out."),
            err,
        );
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
                h("td", {}, h("span", { class: "acct-user" }, u.username, self ? h("span", { class: "you-pill" }, "you") : null)),
                h("td", {}, role),
                h(
                    "td",
                    { class: "acct-actions" },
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

        const name = h("input", { autocomplete: "off", required: true });
        const pw = h("input", { type: "password", autocomplete: "new-password", required: true, minlength: "8" });
        const role = h("select", {}, h("option", { value: "viewer" }, "viewer"), h("option", { value: "admin" }, "admin"));
        const err = h("div", { class: "err" });
        const add = h(
            "form",
            { class: "acct-form acct-add" },
            h("h3", {}, "Add a user"),
            h("div", { class: "acct-fields" }, field("Username", name), field("Password (8+ characters)", pw), field("Role", role), h("button", { type: "submit", class: "primary" }, "Add user")),
            err,
        );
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
            { class: "panel acct" },
            h("h3", {}, "Users"),
            h("p", { class: "muted acct-lede" }, "Viewers can browse the library. Admins can also edit, scan and manage users."),
            h(
                "table",
                { class: "grid acct-table" },
                h("colgroup", {}, h("col"), h("col", { style: "width:150px" }), h("col", { style: "width:230px" })),
                h("thead", {}, h("tr", {}, h("th", {}, "User"), h("th", {}, "Role"), h("th", { class: "num" }, ""))),
                h("tbody", {}, ...rows),
            ),
            add,
        );
    }

    render().catch((ex) => toast(ex.message, true));
    return { el, reload: render, destroy() {} };
}
