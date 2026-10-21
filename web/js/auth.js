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
    const submit = h("button", { class: "primary big-submit", type: "submit" }, setup ? "Create administrator" : "Sign in");

    const form = h(
        "form",
        { class: "auth-box" },
        h("div", { class: "auth-logo" }, "♪"),
        h("h1", {}, setup ? "Welcome to Overture" : "Sign in"),
        h("div", { class: "muted auth-sub" }, setup ? "Create the first administrator account." : "Organize and edit your music metadata."),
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
