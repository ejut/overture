// Runs before the stylesheet paints (a plain script in <head>, not a module) so a saved "plain" look does not
// flash the default dark theme first. Kept out of index.html because the Content-Security-Policy forbids inline scripts.
try {
    var look = localStorage.getItem("overture.look");
    if (look === "plain" || look === "plain-dark") {
        document.documentElement.dataset.look = look;
        if (look === "plain") document.documentElement.style.colorScheme = "light";
    }
} catch (e) {
    /* storage unavailable: the default look */
}
