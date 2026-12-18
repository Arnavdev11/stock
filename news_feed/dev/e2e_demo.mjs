// END-TO-END DEMONSTRATION (local only, fictional data, throwaway keys): offline News Admin -> Phase 1 Worker -> public feed ->
// website build step (news_feed/ci/feed_step.sh, unchanged) -> the website's #news page in a real browser.
//
//   node news_feed/dev/e2e_demo.mjs <stocklens-news checkout> <playwright-core folder> <screenshots folder>
//
// Real components: News Admin's IPC handlers and vault (throwaway vault); the Phase 1 Worker under `wrangler dev --local` with
// Phase 1's fake Cloudflare Pages (both unchanged); this repository's build step and page. Test plumbing only: a local HTTPS proxy
// standing in for <project>.pages.dev (it can also simulate tampering, a rollback and an outage), a local HTTPS server standing in
// for the deployed getstocklens.in, and a throwaway TLS certificate. Nothing is sent to the internet; no production key is used.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import https from "node:https";
import { spawn, execFileSync } from "node:child_process";   // execFileSync: openssl only (before any local server runs)
import { pathToFileURL } from "node:url";

const [P1REPO, PW_CORE, SHOTS] = process.argv.slice(2);
if (!P1REPO || !PW_CORE || !SHOTS) { console.error("usage: e2e_demo.mjs <stocklens-news> <playwright-core> <screenshots>"); process.exit(2); }
const SITE_REPO_SRC = path.resolve(path.dirname(new URL(import.meta.url).pathname), "../..");
const NA = path.join(P1REPO, "news-admin");
const { createHandlers } = await import(pathToFileURL(path.join(NA, "app/main/handlers.mjs")).href);
const F = await import(pathToFileURL(path.join(NA, "app/main/files.mjs")).href);
const { chromium } = await import(pathToFileURL(path.join(PW_CORE, "index.mjs")).href);
const WORKER = 8789, API = 8796, FEEDHTTP = 8799, FEEDHTTPS = 8443, LIVE = 8444;
const FAKE = { FAKE_ACCOUNT_ID: "0123456789abcdef0123456789abcdef", FAKE_PROJECT: "stocklens-news-feed-e2e", FAKE_TOKEN: "e2e-pages-token-not-a-secret-000" };
const PW = "e2e throwaway vault password 7";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let failures = 0;
const check = (ok, what) => { console.log((ok ? "  ok   " : "  FAIL ") + what); if (!ok) failures++; };

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "news-e2e-"));
fs.mkdirSync(SHOTS, { recursive: true });
const procs = [], servers = [];
// ---------- throwaway TLS certificate for 127.0.0.1 ----------
execFileSync("openssl", ["req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
  "-days", "1", "-keyout", path.join(tmp, "key.pem"), "-out", path.join(tmp, "cert.pem")], { stdio: "ignore" });
const TLS = { key: fs.readFileSync(path.join(tmp, "key.pem")), cert: fs.readFileSync(path.join(tmp, "cert.pem")) };

// ---------- News Admin (real handlers, throwaway vault) ----------
F.setDataDir(path.join(tmp, "na"));
const picks = { save: [] };
const h = createHandlers({ showOpenDialog: async () => ({ canceled: true, filePaths: [] }), showSaveDialog: async () => ({ canceled: false, filePath: picks.save.shift() }) });
const call = async (ch, p = {}) => { const r = await h.handle(ch, p); if (!r.ok) throw new Error(ch + ": " + r.error); return r.data; };

// ---------- the pages.dev stand-in: HTTPS proxy to Phase 1's fake Pages site ----------
let mode = "pass", frozen = null;
servers.push(https.createServer(TLS, async (req, res) => {
  if (req.method !== "GET") { res.writeHead(405); return res.end(); }
  if (mode === "down") { res.writeHead(503); return res.end(); }
  if (mode === "rollback" && frozen) { const b = frozen[req.url]; res.writeHead(b === undefined ? 404 : 200); return res.end(b === undefined ? "" : b); }
  const r = await fetch("http://127.0.0.1:" + FEEDHTTP + req.url);
  let b = Buffer.from(await r.arrayBuffer());
  if (mode === "tamper" && req.url.startsWith("/v1/editions/")) b = Buffer.from(b.toString("utf8").replace("TEST", "FAKE"));
  res.writeHead(r.status); res.end(b);
}).listen(FEEDHTTPS, "127.0.0.1"));
// ---------- the getstocklens.in stand-in: HTTPS static server for the last "deployed" site ----------
const LIVE_DIR = path.join(tmp, "live");
servers.push(https.createServer(TLS, (req, res) => {
  const u = new URL(req.url, "https://x"), rel = u.pathname === "/" ? "/index.html" : u.pathname;
  const p = path.join(LIVE_DIR, path.normalize(rel).replace(/^(\.\.[/\\])+/, ""));
  if (!p.startsWith(LIVE_DIR) || !fs.existsSync(p) || !fs.statSync(p).isFile()) { res.writeHead(404); return res.end(); }
  res.writeHead(200, { "content-type": p.endsWith(".html") ? "text/html; charset=utf-8" : "application/json" }); res.end(fs.readFileSync(p));
}).listen(LIVE, "127.0.0.1"));

// ---------- the website repository copy that holds the (test) trust file - never the real repository ----------
const SR = path.join(tmp, "site-repo");
for (const d of ["news_feed", "news_admin"]) fs.cpSync(path.join(SITE_REPO_SRC, d), path.join(SR, d), { recursive: true, filter: (s) => !s.includes("__pycache__") });
fs.copyFileSync(path.join(SITE_REPO_SRC, "index.html"), path.join(SR, "index.html"));
function writeTrust(keys) {
  fs.writeFileSync(path.join(SR, "news_feed_trust.json"), JSON.stringify({ format: "stocklens-news-feed-trust", version: 1, audience: "getstocklens.in",
    feed_url: "https://127.0.0.1:" + FEEDHTTPS, keys, min_sequence: 1, min_feed_version: 1 }, null, 2) + "\n");
}
/* one website build + deploy: run the UNCHANGED step script, then publish the build folder as the live site */
function run(cmd, args, opts) {
  return new Promise((resolve) => { const c = spawn(cmd, args, opts); let out = "", err = ""; c.stdout.on("data", (d) => { out += d; }); c.stderr.on("data", (d) => { err += d; });
    c.on("close", (status) => resolve({ status, stdout: out, stderr: err })); });
}
async function buildAndDeploy(approved = true) {
  const site = path.join(tmp, "_site");
  fs.rmSync(site, { recursive: true, force: true }); fs.mkdirSync(path.join(site, "out"), { recursive: true });
  fs.copyFileSync(path.join(SR, "index.html"), path.join(site, "index.html"));
  const r = await run("bash", [path.join(SR, "news_feed/ci/feed_step.sh"), site], { cwd: tmp,
    env: { ...process.env, NEWS_PUBLIC_DISPLAY_APPROVED: approved ? "true" : "false", NEWS_FEED_SITE: "https://127.0.0.1:" + LIVE,
      NEWS_FEED_CACHE: path.join(tmp, "cache"), CURL_CA_BUNDLE: path.join(tmp, "cert.pem") } });
  const line = r.stdout.trim().split("\n").filter((l) => l.startsWith("{")).pop();
  fs.rmSync(LIVE_DIR, { recursive: true, force: true }); fs.cpSync(site, LIVE_DIR, { recursive: true });
  if (process.env.E2E_DEBUG) console.log("    [build] stdout:", r.stdout.trim().slice(-600), "| stderr:", r.stderr.trim().slice(-600));
  return { status: r.status, decision: line ? JSON.parse(line) : null, stdout: r.stdout, stderr: r.stderr };
}
let browser;
async function view(shot) {
  const ctx = await browser.newContext({ ignoreHTTPSErrors: true, viewport: { width: 1100, height: 900 } });
  const page = await ctx.newPage();
  const external = [];
  page.on("request", (q) => { const u = new URL(q.url()); if (u.origin !== "https://127.0.0.1:" + LIVE) external.push(u.origin + u.pathname); });
  await page.goto("https://127.0.0.1:" + LIVE + "/index.html#news");
  await page.waitForSelector("#newsView [data-news-state], #newsView [data-news-edition], #newsView .nw-sec", { timeout: 20000 });
  await sleep(300);
  const cards = await page.$$eval("#newsView article[data-news-edition]", (as) => as.map((a) => ({ id: a.getAttribute("data-news-edition"), text: a.querySelector(".nw-head").textContent, bold: !!a.querySelector(".nw-head b") })));
  const empty = await page.$("#newsView [data-news-state]") !== null;
  await (await page.$("#newsView")).screenshot({ path: path.join(SHOTS, shot) });
  await ctx.close();
  return { cards, empty, external };
}
const fetchBuf = (u) => new Promise((resolve, reject) => https.get(u, { ca: TLS.cert }, (res) => { const parts = []; res.on("data", (d) => parts.push(d)); res.on("end", () => resolve(Buffer.concat(parts))); }).on("error", reject));
const fetchJson = async (u) => JSON.parse((await fetchBuf(u)).toString("utf8"));

try {
  const st = await call("vault:create", { password: PW, confirm: PW });
  const today = st.today;
  const TEXTS = ["TEST Alpha Fictional Rail Ltd \u2013 Wins \u20b9100 Cr order for 10 test coaches (fictional).",
                 "TEST Beta Fictional Power Ltd \u2013 Acquires 51% of a test solar firm <b>not bold</b> & 'quoted' (fictional).",
                 "TEST Gamma Fictional Bank Ltd \u2013 Rating reaffirmed at TEST-AA (fictional)."];
  for (const [category, text] of [["order-wins", TEXTS[0]], ["acquisitions", TEXTS[1]], ["credit-ratings", TEXTS[2]]]) await call("item:add", { category, edition_date: today, text });
  for (const it of await call("items:list", { edition_date: today, status: "draft" })) { await call("item:update", { id: it.id, fields: { rights: "own-wording" } }); await call("item:approve", { id: it.id }); }
  const ed1 = path.join(tmp, "ed1.json"); picks.save.push(ed1);
  await call("edition:sign", { edition_date: today, confirm: true });
  const trusted = JSON.parse((await call("app:status")).trusted_keys);
  writeTrust(trusted);

  procs.push(spawn("node", [path.join(P1REPO, "tools/fake-cloudflare-server.mjs")], { env: { ...process.env, FAKE_API_PORT: String(API), FAKE_SITE_PORT: String(FEEDHTTP), ...FAKE }, stdio: "ignore" }));
  fs.writeFileSync(path.join(tmp, "dev.vars"), "PUBLISHING_ENABLED=true\nTRUSTED_KEYS=" + JSON.stringify(trusted) + "\nCF_API_BASE=http://127.0.0.1:" + API +
    "\nFEED_URL=http://127.0.0.1:" + FEEDHTTP + "\nCF_ACCOUNT_ID=" + FAKE.FAKE_ACCOUNT_ID + "\nPAGES_PROJECT=" + FAKE.FAKE_PROJECT + "\nCF_PAGES_TOKEN=" + FAKE.FAKE_TOKEN + "\n");
  procs.push(spawn("npx", ["wrangler", "dev", "--local", "--port", String(WORKER), "--ip", "127.0.0.1", "--env-file", path.join(tmp, "dev.vars"), "--persist-to", path.join(tmp, "state")],
    { cwd: path.join(P1REPO, "worker"), env: { ...process.env, WRANGLER_SEND_METRICS: "false", CI: "1" }, stdio: "ignore", detached: true }));
  for (let i = 0; i < 120; i++) { try { if ((await fetch("http://127.0.0.1:" + WORKER + "/v1/status")).ok) break; } catch (e) { /* starting */ } await sleep(500); }
  const send = async (file) => { const body = fs.readFileSync(file, "utf8"); const r = await fetch("http://127.0.0.1:" + WORKER + "/v1/editions", { method: "POST", body, headers: { "content-type": "application/json", "content-length": String(Buffer.byteLength(body)) } }); return { status: r.status, body: await r.json() }; };
  browser = await chromium.launch({ executablePath: "/usr/bin/google-chrome", args: process.getuid && process.getuid() === 0 ? ["--no-sandbox"] : [] });

  console.log("1. Publish: News Admin signs -> Phase 1 Worker -> feed -> website build -> page");
  check((await send(ed1)).status === 202, "the Phase 1 Worker accepted and published the signed edition");
  let b = await buildAndDeploy();
  check(b.status === 0 && b.decision && b.decision.decision === "publish" && b.decision.editions === 1, "website build: decision publish, 1 edition (" + JSON.stringify(b.decision && b.decision.decision) + ")");
  let v = await view("e2e-1-published.png");
  check(v.cards.length === 3, "the #news page shows the 3 signed items");
  check(JSON.stringify(v.cards.map((c) => c.text).sort()) === JSON.stringify(TEXTS.slice().sort()), "each card's text is exactly the signed text (\u20b9, %, quotes kept)");
  check(v.cards.every((c) => !c.bold), "HTML inside the signed text is shown as text, never as markup");
  check(!v.external.some((x) => /news|127\.0\.0\.1:8443|pages\.dev/.test(x)), "news is read only from the site itself; the browser never contacts the feed (other requests by the page: " + ([...new Set(v.external.map((x) => new URL(x).hostname))].join(", ") || "none") + ")");
  const published = fs.readFileSync(path.join(LIVE_DIR, "out/news_editions.json"), "utf8");
  frozen = {}; for (const u of ["/v1/feed.json", ...(await fetchJson("https://127.0.0.1:" + FEEDHTTPS + "/v1/feed.json")).editions.map((e) => "/" + e.path)])
    frozen[u] = await fetchBuf("https://127.0.0.1:" + FEEDHTTPS + u);

  console.log("2. Correction: one item rejected, one corrected, re-signed (higher sequence)");
  const items = await call("items:list", { edition_date: today, status: "approved" });
  const beta = items.find((i) => i.text.includes("Beta")), gamma = items.find((i) => i.text.includes("Gamma"));
  await call("item:unapprove", { id: gamma.id }); await call("item:reject", { id: gamma.id });
  await call("item:unapprove", { id: beta.id });
  const corrected = TEXTS[1].replace("51%", "60%").replace("(fictional)", "(fictional, corrected)");
  await call("item:update", { id: beta.id, fields: { text: corrected } }); await call("item:approve", { id: beta.id });
  const ed2 = path.join(tmp, "ed2.json"); picks.save.push(ed2);
  await call("edition:sign", { edition_date: today, confirm: true });
  check((await send(ed2)).body.replaced === true, "the Phase 1 Worker replaced the date with the correction");
  b = await buildAndDeploy();
  check(b.decision.decision === "publish", "website build: decision publish (the correction passes the replay rules)");
  v = await view("e2e-2-corrected.png");
  check(v.cards.length === 2 && v.cards.some((c) => c.text === corrected) && !v.cards.some((c) => c.text.includes("Gamma")), "the page shows the corrected edition only");

  console.log("3. Attacks on the feed host (pages.dev stand-in) - the last verified news must stay");
  const before = fs.readFileSync(path.join(LIVE_DIR, "out/news_editions.json"), "utf8");
  mode = "tamper"; b = await buildAndDeploy();
  check(b.decision.decision === "carry-forward" && b.decision.reasons.some((r) => /payload_sha256|signature|canonical/.test(r)), "tampered edition text: refused, carry-forward (" + b.decision.reasons[0] + ")");
  v = await view("e2e-3-tampered-feed-refused.png");
  check(v.cards.length === 2 && !v.cards.some((c) => c.text.includes("FAKE")), "the page still shows the verified correction; no tampered word appears");
  mode = "rollback"; b = await buildAndDeploy();
  check(b.decision.decision === "carry-forward" && b.decision.reasons.some((r) => /replay/.test(r)), "rolled-back (older) feed: refused as a replay, carry-forward");
  mode = "down"; b = await buildAndDeploy();
  check(b.decision.decision === "carry-forward", "feed unreachable: carry-forward");
  check(JSON.parse(fs.readFileSync(path.join(LIVE_DIR, "out/news_editions.json"), "utf8")).editions[0].payload_sha256 === JSON.parse(before).editions[0].payload_sha256, "after all three, the deployed news is still the verified correction");
  mode = "pass";

  console.log("4. Trusted-key control and the display gate");
  const other = JSON.parse(fs.readFileSync(path.join(SITE_REPO_SRC, "tests/fixtures/news_feed/trust-test-key-B.json"), "utf8")).keys;
  writeTrust(other); b = await buildAndDeploy();
  check(b.decision.decision === "none", "a website that pins a different key shows nothing (the Worker's key list alone is not enough)");
  v = await view("e2e-4-wrong-pinned-key.png");
  check(v.cards.length === 0 && v.empty, "the page shows the empty state");
  writeTrust(trusted);
  fs.rmSync(path.join(tmp, "live", "out"), { recursive: true, force: true });                 // the previous deploy had no news file
  b = await buildAndDeploy(false);
  check(b.decision.decision === "publish" && !fs.existsSync(path.join(LIVE_DIR, "out/news_editions.json")), "display gate closed: verified, but no news file is written");
  v = await view("e2e-5-gate-closed.png");
  check(v.cards.length === 0 && v.empty, "the page shows the empty state while the gate is closed");
  b = await buildAndDeploy(true);
  check(b.decision.decision === "publish", "gate open again: published (the build cache anchor kept the replay floor)");

  console.log("5. Withdrawal");
  const wd = path.join(tmp, "wd.json"); picks.save.push(wd);
  await call("edition:withdraw", { edition_date: today, confirm_text: "WITHDRAW" });
  check((await send(wd)).status === 202, "the Phase 1 Worker accepted the signed withdrawal");
  b = await buildAndDeploy();
  check(b.decision.decision === "publish" && b.decision.editions === 0, "website build: the withdrawn date is gone (0 editions)");
  v = await view("e2e-6-withdrawn.png");
  check(v.cards.length === 0, "the page no longer shows the withdrawn edition");
  check(!published.includes("FAKE"), "no tampered text was ever deployed");
} catch (e) {
  check(false, "unexpected error: " + (e && e.stack || e));
} finally {
  if (browser) await browser.close().catch(() => {});
  for (const s of servers) s.close();
  for (const p of procs) { try { process.kill(-p.pid); } catch (e) { try { p.kill(); } catch (e2) { /* gone */ } } }
  fs.rmSync(tmp, { recursive: true, force: true });
}
console.log("\nEND-TO-END DEMO:", failures ? failures + " FAILURE(S)" : "PASS");
process.exit(failures ? 1 : 0);
