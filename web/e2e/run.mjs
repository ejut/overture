// End-to-end smoke test: starts Overture against a throwaway demo library and drives the UI in a
// real browser. Needs Chrome and puppeteer-core (`npm install --no-save puppeteer-core`).
//
//   CHROME_PATH=/path/to/chrome PYTHON=.venv/bin/python node web/e2e/run.mjs
import { spawn, execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import puppeteer from "puppeteer-core";

const root = resolve(new URL("../..", import.meta.url).pathname);
const python = process.env.PYTHON ?? "python";
const chrome = process.env.CHROME_PATH ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const port = 8900 + Math.floor(Math.random() * 90);
const base = `http://127.0.0.1:${port}`;
const dir = mkdtempSync(join(tmpdir(), "overture-e2e-"));
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

let failures = 0;
const check = (ok, what) => {
    console.log(`${ok ? "ok  " : "FAIL"} ${what}`);
    if (!ok) failures++;
};

execFileSync(python, [join(root, "scripts/seed_demo.py"), join(dir, "music")], {
    cwd: root,
    stdio: "ignore",
});
const server = spawn(python, ["-m", "uvicorn", "overture.main:app", "--port", String(port)], {
    cwd: root,
    env: {
        ...process.env,
        OVERTURE_LIBRARY_ROOTS: join(dir, "music"),
        OVERTURE_DATA_DIR: join(dir, "data"),
        OVERTURE_ADMIN_USER: "demo",
        OVERTURE_ADMIN_PASSWORD: "demo-password",
        OVERTURE_BACKUP_DIR: "",
    },
    stdio: "ignore",
});

async function ready() {
    for (let i = 0; i < 60; i++) {
        try {
            if ((await fetch(`${base}/api/health`)).ok) return;
        } catch {
            /* not up yet */
        }
        await wait(250);
    }
    throw new Error("server did not start");
}

const browser = await puppeteer.launch({
    executablePath: chrome,
    headless: true,
    args: ["--no-sandbox"],
    defaultViewport: { width: 1200, height: 640 },
});
try {
    await ready();
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
    page.on("console", (m) => m.type() === "error" && !/\b(401|403|404|409|422)\b/.test(m.text()) && errors.push(`console: ${m.text()}`));
    const text = (sel) => page.$eval(sel, (e) => e.textContent.replace(/\s+/g, " ").trim());
    const click = (label, sel = "button") => page.evaluate((l, s) => [...document.querySelectorAll(s)].find((b) => b.textContent.trim() === l)?.click(), label, sel);
    const rows = () => page.$$eval("tbody tr:not(.spacer)", (r) => r.length);

    // ---- sign in -----------------------------------------------------------------------------
    await page.goto(base, { waitUntil: "networkidle0" });
    check((await text(".auth-box h1")).startsWith("Sign in"), "login screen is shown first");
    await page.type("input[name=username]", "demo");
    await page.type("input[name=password]", "wrong-wrong");
    await page.click("button[type=submit]");
    await wait(500);
    check((await text(".auth-box .err")).includes("wrong username or password"), "a wrong password is refused");
    await page.$eval("input[name=password]", (i) => (i.value = ""));
    await page.type("input[name=password]", "demo-password");
    await page.click("button[type=submit]");
    await wait(1200);
    check((await page.evaluate(() => document.body.dataset.mode)) === "app", "signed in");
    check((await text(".stat")).startsWith("14"), "overview shows 14 tracks");

    // ---- browse, sort, search ----------------------------------------------------------------
    await page.goto(`${base}/#/tracks`, { waitUntil: "networkidle0" });
    await wait(500);
    check((await rows()) === 14, "track list shows 14 rows");
    await click("Title", "th.sortable");
    await wait(600);
    const firstTitle = await page.$eval("tbody tr:not(.spacer) td:nth-child(1)", (e) => e.textContent);
    check(firstTitle === "Airbag", `sorting by title puts Airbag first (got ${firstTitle})`);
    await page.goto(`${base}/#/tracks?q=${encodeURIComponent("artist:miles year:1959")}`, { waitUntil: "networkidle0" });
    await wait(600);
    check((await rows()) === 5, "the search language finds the 5 Miles Davis tracks");

    // ---- edit in the side panel: select, stage, apply, undo ----------------------------------
    await page.goto(`${base}/#/tracks?q=${encodeURIComponent("artist:bjork")}`, { waitUntil: "networkidle0" });
    await wait(500);
    const trs = await page.$$("tbody tr:not(.spacer)");
    await trs[0].click();
    await page.keyboard.down("Shift");
    await trs[3].click();
    await page.keyboard.up("Shift");
    await wait(200);
    check((await text("aside h3")) === "4 tracks", "shift-click selects a range");
    check((await text(".foot-sel")).startsWith("4 selected"), "the footer shows the selection");
    const albumInput = await page.evaluateHandle(() => [...document.querySelectorAll("aside .field")].find((f) => f.textContent.trim() === "Album").querySelector("input"));
    await albumInput.type(" (Remaster)");
    await click("Stage", "aside button");
    await wait(1200);
    check((await page.evaluate(() => location.hash)).startsWith("#/staged"), "staging opens the changeset");
    check((await text(".count-pill")) === "4 pending", "the changeset lists the 4 files");
    await click("Apply", "main button");
    await wait(2500);
    check((await text(".count-pill")) === "4 applied", "apply succeeds in the background");
    await click("Undo", "main button");
    await wait(2500);
    check((await text(".count-pill")) === "4 undone", "undo restores the files");

    // ---- Organize: rename files from tags, then undo -----------------------------------------
    await page.goto(`${base}/#/tracks?q=${encodeURIComponent("artist:miles")}`, { waitUntil: "networkidle0" });
    await wait(500);
    await (await page.$("tbody tr:not(.spacer)")).click();
    await page.goto(`${base}/#/organize`, { waitUntil: "networkidle0" });
    await wait(500);
    await click("Rename files from tags", ".org-tool");
    await wait(1500);
    check((await text(".org-actions button")) === "Stage for 1 song", "the tool works on the selected song");
    await page.click(".org-actions button");
    await wait(1500);
    check((await text(".count-pill")) === "1 pending", "rename staged for review");
    await click("Apply", "main button");
    await wait(2500);
    check((await text(".count-pill")) === "1 applied", "rename applied");
    await click("Undo", "main button");
    await wait(2500);
    check((await text(".count-pill")) === "1 undone", "rename undone");

    // ---- audit -------------------------------------------------------------------------------
    await page.goto(`${base}/#/audit`, { waitUntil: "networkidle0" });
    await wait(600);
    await click("Run audit");
    await wait(2500);
    check((await page.$$eval(".check-item", (r) => r.length)) > 10, "audit lists its checks");

    // ---- accounts ----------------------------------------------------------------------------
    await page.goto(`${base}/#/account`, { waitUntil: "networkidle0" });
    await wait(600);
    await click("Sign out");
    await wait(900);
    check((await text(".auth-box h1")).startsWith("Sign in"), "signing out returns to the login screen");

    check(errors.length === 0, `no browser errors${errors.length ? `: ${errors.join(" | ")}` : ""}`);
} catch (err) {
    console.error(err);
    failures++;
} finally {
    await browser.close();
    server.kill();
    rmSync(dir, { recursive: true, force: true });
}
console.log(failures ? `\n${failures} check(s) failed` : "\nall checks passed");
process.exit(failures ? 1 : 0);
