// Browser tests: loads the real unpacked extension into headless Chrome and
// checks the fixture pages in test/pages. Needs puppeteer-core and Chrome.
//   PUPPETEER_CORE=/path/to/puppeteer-core CHROME=/usr/bin/google-chrome npm run test:browser
// Screenshots and results.json go to $OUT (default test/browser/out).
import http from "node:http";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const extDir = path.resolve(here, "../..");
const pagesDir = path.resolve(here, "../pages");
const OUT = process.env.OUT || path.join(here, "out");
const CHROME = process.env.CHROME || "/usr/bin/google-chrome";
const spec = process.env.PUPPETEER_CORE || "puppeteer-core";
const { default: puppeteer } = await import(path.isAbsolute(spec) ? pathToFileURL(spec).href : spec);

await fs.mkdir(OUT, { recursive: true });
const results = [];
function check(name, ok, detail) {
  results.push({ name, ok: Boolean(ok), detail });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok || detail === undefined ? "" : "  -> " + JSON.stringify(detail)}`);
}
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

// ---------- local server for the fixture pages ----------
const server = http.createServer(async (req, res) => {
  if (req.url === "/favicon.ico") return res.writeHead(204).end();
  const file = path.join(pagesDir, path.normalize(decodeURIComponent(req.url.split("?")[0])).replace(/^([/\\])+/, ""));
  if (!file.startsWith(pagesDir)) return res.writeHead(403).end();
  try {
    const body = await fs.readFile(file);
    res.writeHead(200, { "content-type": "text/html; charset=utf-8" }).end(body);
  } catch {
    res.writeHead(404).end("not found");
  }
});
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}`;

// ---------- browser with the extension ----------
const browser = await puppeteer.launch({
  executablePath: CHROME,
  headless: true,
  pipe: true,
  enableExtensions: [extDir],
  args: ["--no-sandbox", "--lang=en-US", "--font-render-hinting=none"],
  defaultViewport: { width: 860, height: 900 },
});

try {
  const swTarget = await browser.waitForTarget(
    (t) => t.type() === "service_worker" && t.url().endsWith("/src/background.js"),
    { timeout: 15000 },
  );
  const worker = await swTarget.worker();
  const extId = new URL(swTarget.url()).host;
  check("extension loads (service worker running)", Boolean(extId), extId);

  const setSettings = (enabled, siteMode) =>
    worker.evaluate(
      (enabled, siteMode) => chrome.storage.sync.set({ enabled, sites: siteMode ? { "127.0.0.1": siteMode } : {} }),
      enabled,
      siteMode,
    );
  await setSettings(true, null);

  async function open(name) {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    await page.goto(`${base}/${name}`, { waitUntil: "load" });
    page.errors = errors;
    return page;
  }

  async function settle(page, ms = 600) {
    await page.waitForFunction(() => document.documentElement.classList.contains("rtlfix-on"), { timeout: 5000 }).catch(() => {});
    await wait(ms);
  }

  async function expectations(page) {
    return page.evaluate(() =>
      Array.from(document.querySelectorAll("[data-expect]")).map((el) => {
        const cs = getComputedStyle(el);
        return {
          id: el.id || el.tagName + ":" + el.textContent.slice(0, 20),
          expect: el.dataset.expect,
          dir: cs.direction,
          touched: el.hasAttribute("data-rtlfix"),
          touchNo: el.dataset.touch === "no",
          align: el.dataset.align || null,
          textAlign: cs.textAlign,
        };
      }),
    );
  }

  function checkExpectations(label, rows) {
    for (const r of rows) {
      const ok = r.dir === r.expect && (!r.touchNo || !r.touched) && (!r.align || r.textAlign === r.align);
      check(`${label}: #${r.id} reads ${r.expect}${r.touchNo ? ", untouched" : ""}${r.align ? ", aligned " + r.align : ""}`, ok, r);
    }
  }

  // ---------- 1. mixed page ----------
  await setSettings(true, "off");
  const mixed = await open("mixed.html");
  await wait(500);
  await mixed.screenshot({ path: path.join(OUT, "mixed-before.png"), fullPage: true });
  await setSettings(true, null);
  await settle(mixed);
  await mixed.screenshot({ path: path.join(OUT, "mixed-after.png"), fullPage: true });
  checkExpectations("mixed", await expectations(mixed));

  const codeTouched = await mixed.evaluate(() => document.querySelector("#code [data-rtlfix], #code[data-rtlfix]") !== null);
  check("mixed: code block is never touched", !codeTouched);

  const shadowDir = await mixed.evaluate(() => {
    const p = document.getElementById("card").shadowRoot.getElementById("shadow-p");
    return getComputedStyle(p).direction;
  });
  check("mixed: text inside a web component (shadow DOM) is fixed", shadowDir === "rtl", shadowDir);

  const frame = mixed.frames().find((f) => f !== mixed.mainFrame());
  const frameDir = frame ? await frame.evaluate(() => getComputedStyle(document.getElementById("inner")).direction).catch((e) => String(e)) : "no frame";
  check("mixed: text inside an iframe is fixed", frameDir === "rtl", frameDir);

  // typing in an input
  await mixed.type("#field", "npm install خلص من غير errors", { delay: 10 });
  await wait(250);
  const field = await mixed.$eval("#field", (el) => ({ dir: getComputedStyle(el).direction, value: el.value }));
  check("typing: input switches to RTL for Arabic-majority text", field.dir === "rtl", field);
  check("typing: input keeps exactly what was typed", field.value === "npm install خلص من غير errors", field.value);
  await mixed.$eval("#field", (el) => {
    el.value = "";
    el.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await wait(150);
  const cleared = await mixed.$eval("#field", (el) => ({ dirAttr: el.getAttribute("dir"), marked: el.hasAttribute("data-rtlfix") }));
  check("typing: emptied input goes back to the page's own direction", cleared.dirAttr === null && !cleared.marked, cleared);

  // textarea: starts English, becomes Arabic-majority
  await mixed.type("#area", "Hello there, how are you", { delay: 5 });
  await wait(200);
  const areaA = await mixed.$eval("#area", (el) => getComputedStyle(el).direction);
  await mixed.type("#area", " كله تمام والحمد لله يا صديقي العزيز جدا", { delay: 5 });
  await wait(200);
  const areaB = await mixed.$eval("#area", (el) => getComputedStyle(el).direction);
  check("typing: textarea stays LTR for English", areaA === "ltr", areaA);
  check("typing: textarea turns RTL once most words are Arabic", areaB === "rtl", areaB);

  // rich editor: stylesheet only, typing must stay intact
  await mixed.click("#editor");
  await mixed.keyboard.type("مرحبا world كيف الحال");
  await mixed.keyboard.press("Enter");
  await mixed.keyboard.type("Hello there عامل ايه");
  await wait(250);
  const editor = await mixed.$eval("#editor", (el) => ({
    text: el.innerText.replace(/\n+/g, "\n").trim(),
    bidi: getComputedStyle(el).unicodeBidi,
    marked: el.querySelector("[data-rtlfix]") !== null || el.hasAttribute("data-rtlfix"),
  }));
  check("editor: typed text is intact (cursor not broken)", editor.text === "مرحبا world كيف الحال\nHello there عامل ايه", editor.text);
  check("editor: per-paragraph direction via stylesheet (unicode-bidi: plaintext)", editor.bidi === "plaintext", editor.bidi);
  check("editor: no attributes written inside the editor", !editor.marked);
  await mixed.screenshot({ path: path.join(OUT, "mixed-typing.png"), fullPage: true });

  // force mode
  await setSettings(true, "force");
  await wait(700);
  const forced = await mixed.$eval("#p4", (el) => getComputedStyle(el).direction);
  check("force mode: English-majority line with Arabic turns RTL", forced === "rtl", forced);
  await setSettings(true, null);
  await wait(700);
  const back = await mixed.$eval("#p4", (el) => ({ dir: getComputedStyle(el).direction, marked: el.hasAttribute("data-rtlfix") }));
  check("back to auto: that line returns to LTR and is untouched", back.dir === "ltr" && !back.marked, back);

  // switch off: everything restored exactly
  await setSettings(true, "off");
  await wait(500);
  const offState = await mixed.evaluate(() => ({
    marked: document.querySelectorAll("[data-rtlfix]").length + document.getElementById("card").shadowRoot.querySelectorAll("[data-rtlfix]").length,
    rootOn: document.documentElement.classList.contains("rtlfix-on"),
    twSpanDir: document.getElementById("tw-span").getAttribute("dir"),
    leftAlign: getComputedStyle(document.getElementById("left")).textAlign,
    p1Dir: document.getElementById("p1").getAttribute("dir"),
  }));
  check(
    "off for this site: every change undone (site dir='auto' restored, alignment back)",
    offState.marked === 0 && !offState.rootOn && offState.twSpanDir === "auto" && offState.leftAlign === "left" && offState.p1Dir === null,
    offState,
  );
  await setSettings(false, null);
  await wait(400);
  const globalOff = await mixed.evaluate(() => document.querySelectorAll("[data-rtlfix]").length);
  check("global switch off: page stays untouched", globalOff === 0, globalOff);
  await setSettings(true, null);
  await wait(600);
  const onAgain = await mixed.evaluate(() => document.querySelectorAll("[data-rtlfix]").length);
  check("switch back on: fixes come back", onAgain > 5, onAgain);
  check("mixed: no page errors", mixed.errors.length === 0, mixed.errors);

  // ---------- 2. popup ----------
  await mixed.bringToFront();
  const [tab] = await worker.evaluate(() => chrome.tabs.query({ active: true, lastFocusedWindow: true }));
  const popup = await browser.newPage();
  await popup.setViewport({ width: 320, height: 420 });
  await popup.goto(`chrome-extension://${extId}/popup/popup.html?tabId=${tab.id}`, { waitUntil: "load" });
  await wait(500);
  const popupState = await popup.evaluate(() => ({
    host: document.getElementById("host").textContent,
    status: document.getElementById("status").textContent,
    checked: document.querySelector('input[name="mode"]:checked')?.value,
    shortcut: document.getElementById("shortcut").textContent,
  }));
  check("popup: shows the site and how many blocks are fixed", popupState.host === "127.0.0.1" && /blocks? fixed/.test(popupState.status), popupState);
  await popup.screenshot({ path: path.join(OUT, "popup-on.png"), fullPage: true });
  await popup.click('input[name="mode"][value="off"] + span');
  await wait(700);
  const afterPopupOff = await mixed.evaluate(() => document.querySelectorAll("[data-rtlfix]").length);
  const popupStatus = await popup.$eval("#status", (el) => el.textContent);
  check("popup: choosing Off undoes the page", afterPopupOff === 0 && /Off on this site/.test(popupStatus), { afterPopupOff, popupStatus });
  await popup.screenshot({ path: path.join(OUT, "popup-off.png"), fullPage: true });
  await popup.click('input[name="mode"][value="auto"] + span');
  await wait(500);
  await popup.close();

  // ---------- 3. Arabic page ----------
  const rtl = await open("rtl-page.html");
  await settle(rtl);
  checkExpectations("arabic page", await expectations(rtl));
  // Viewport shot: Chrome offsets full-page screenshots of RTL documents.
  await rtl.screenshot({ path: path.join(OUT, "rtl-page-after.png") });
  check("arabic page: no page errors", rtl.errors.length === 0, rtl.errors);

  // ---------- 4. streaming answer + live chat ----------
  const stream = await open("streaming.html");
  await stream.waitForFunction(() => document.getElementById("answer").dataset.done && document.getElementById("chat").dataset.done, { timeout: 10000 });
  await wait(500);
  const st = await stream.evaluate(() => {
    const d = (id) => {
      const el = document.getElementById(id);
      return { dir: getComputedStyle(el).direction, marked: el.hasAttribute("data-rtlfix") };
    };
    return { answer: d("answer"), m0: d("m0"), m1: d("m1"), m2: d("m2"), m3: d("m3") };
  });
  check("streaming: answer that ends mostly Arabic reads RTL", st.answer.dir === "rtl", st.answer);
  check("live chat: new Arabic bubbles are fixed", st.m0.dir === "rtl" && st.m2.dir === "rtl", st);
  check("live chat: English bubbles are left alone", st.m1.dir === "ltr" && !st.m1.marked && st.m3.dir === "ltr" && !st.m3.marked, st);
  await stream.screenshot({ path: path.join(OUT, "streaming-after.png"), fullPage: true });

  // ---------- 5. a page that fights back ----------
  const fight = await open("fighter.html");
  const stopped = await fight
    .waitForFunction(() => document.documentElement.classList.contains("rtlfix-paused"), { timeout: 25000 })
    .then(() => true)
    .catch(() => false);
  const r1 = await fight.evaluate(() => window.__siteRenders);
  await wait(2000);
  const t0 = Date.now();
  const r2 = await fight.evaluate(() => window.__siteRenders);
  const rtt = Date.now() - t0;
  const leftovers = await fight.evaluate(() => document.querySelectorAll("[data-rtlfix]").length);
  check("circuit breaker: stops itself on a page that keeps undoing the fix", stopped, { stopped });
  check("circuit breaker: the loop really ends (no more re-renders)", r1 === r2, { r1, r2 });
  check("circuit breaker: page stays responsive", rtt < 200, { rtt });
  check("circuit breaker: page left clean after stopping", leftovers === 0, { leftovers });

  // ---------- 6. big page ----------
  async function bigRun(siteMode) {
    await setSettings(true, siteMode);
    const page = await browser.newPage();
    await page.evaluateOnNewDocument(() => {
      window.__long = [];
      new PerformanceObserver((l) => l.getEntries().forEach((e) => window.__long.push(Math.round(e.duration)))).observe({ type: "longtask", buffered: true });
    });
    await page.goto(`${base}/big.html`, { waitUntil: "load" });
    const t = Date.now();
    if (siteMode !== "off") {
      await page.waitForFunction(() => document.querySelectorAll("[data-rtlfix]").length >= 5000, { timeout: 30000, polling: 100 });
    } else {
      await wait(1500);
    }
    const fixMs = Date.now() - t;
    await wait(300);
    const info = await page.evaluate(() => ({
      long: window.__long.slice().sort((a, b) => b - a).slice(0, 5),
      marked: document.querySelectorAll("[data-rtlfix]").length,
      enMarked: document.querySelectorAll("p.en[data-rtlfix]").length,
    }));
    await page.close();
    return { fixMs, ...info };
  }
  const bigOff = await bigRun("off");
  const bigOn = await bigRun(null);
  check("big page: all 5,000 Arabic paragraphs fixed, 0 English touched", bigOn.marked === 5000 && bigOn.enMarked === 0, bigOn);
  check("big page: no main-thread task over 100 ms", Math.max(0, ...bigOn.long) < 100, { with: bigOn.long, without: bigOff.long, fixMs: bigOn.fixMs });
  results.push({ name: "big page timing", ok: true, detail: { withFixer: bigOn, withoutFixer: bigOff } });
} finally {
  await browser.close();
  server.close();
}

const failed = results.filter((r) => !r.ok);
await fs.writeFile(path.join(OUT, "results.json"), JSON.stringify(results, null, 2));
console.log(`\n${results.length - failed.length}/${results.length} passed`);
process.exit(failed.length ? 1 : 0);
