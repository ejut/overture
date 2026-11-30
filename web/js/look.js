// Runs before the stylesheet paints (a plain script in <head>, not a module) so the page does not flash the wrong
// look first. Kept out of index.html because the Content-Security-Policy forbids inline scripts. Mirrors getLook()
// in appearance.js: a saved "plain" or "plain-dark", the old "classic" as dark, else the system's setting.
(function () {
    var look = null;
    try {
        look = localStorage.getItem("overture.look");
    } catch (e) {
        /* storage unavailable */
    }
    if (look === "classic") look = "plain-dark";
    if (look !== "plain" && look !== "plain-dark") look = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "plain-dark" : "plain";
    document.documentElement.dataset.look = look;
    document.documentElement.style.colorScheme = look === "plain" ? "light" : "dark";
})();
