import { api } from "./api.js";
import { h } from "./dom.js";

/** First-run setup or login form. `onSignedIn(user)` is called after success. */
export function authScreen(status, onSignedIn) {
    const setup = status.setup_required;
    const error = h("div", { class: "err" });
    const field = (label, props) => h("label", { class: "stack" }, label, h("input", { required: true, ...props }));

    const username = field("Username", {
        name: "username",
        autocomplete: "username",
        autofocus: true,
    });
    const password = field(setup ? "Choose a password (8+ characters)" : "Password", {
        name: "password",
        type: "password",
        autocomplete: setup ? "new-password" : "current-password",
    });
    const code = setup
        ? field("Setup code (printed in the server log)", {
              name: "code",
              autocomplete: "off",
              spellcheck: "false",
          })
        : null;
    const submit = h("button", { class: "primary", type: "submit" }, setup ? "Create administrator" : "Sign in");

    const form = h(
        "form",
        { class: "auth-box" },
        h("h3", {}, setup ? "Welcome to Overture" : "Sign in to Overture"),
        setup ? h("div", { class: "muted" }, "Create the first administrator account.") : null,
        username,
        password,
        code,
        submit,
        error,
    );

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        error.textContent = "";
        submit.disabled = true;
        try {
            const body = {
                username: username.querySelector("input").value,
                password: password.querySelector("input").value,
            };
            if (setup) body.setup_code = code.querySelector("input").value;
            onSignedIn(
                await api(setup ? "/auth/setup" : "/auth/login", {
                    method: "POST",
                    body,
                }),
            );
        } catch (err) {
            error.textContent = err.message;
            password.querySelector("input").value = "";
        } finally {
            submit.disabled = false;
        }
    });
    return h("div", { class: "auth-wrap" }, form);
}
