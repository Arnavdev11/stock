// Offline tests of the single-file News Admin page (news_admin_web/): saved NSE/BSE feed import, hostile files, item rules,
// the encrypted vault, and static security checks of the built HTML.   Run: node tests/test_news_admin_web.js
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs"), path = require("path"), crypto = require("crypto");

const ROOT = path.join(__dirname, "..");
const WEB = path.join(ROOT, "news_admin_web");
const NA = require(path.join(WEB, "src", "core.js"));
const SAMPLES = path.join(WEB, "samples");
const DIRECTORY = JSON.parse(fs.readFileSync(path.join(ROOT, "tests", "fixtures", "news_admin", "stock_directory_sample.json"), "utf8"));
const NOW = new Date("2026-12-12T13:00:00+05:30");
const PW = "correct horse battery 42";
const enc = (s) => new TextEncoder().encode(s);
const sample = (f) => fs.readFileSync(path.join(SAMPLES, f));

async function importInto(st, file, exchange) {
  const r = NA.feeds.parse(typeof file === "string" ? sample(file) : file, exchange);
  const res = await NA.state.addDrafts(st, r.records, NOW);
  return { parsed: r, ...res };
}
function freshState() { const st = NA.state.empty(); st.directory = DIRECTORY; return st; }
const rss = (items, channel) => `<?xml version="1.0"?><rss version="2.0"><channel><title>${channel || "NSE News - Latest Announcements"}</title>${items}</channel></rss>`;
const item = (t, l, d, p) => `<item><title>${t}</title><link>${l}</link><description>${d}</description><pubDate>${p}</pubDate></item>`;

// ------------------------------------------------------------------------------------------------ import: samples
test("NSE RSS sample: 6 records, fields extracted, all pending, rights review or blocked, duplicate flagged", async () => {
  const st = freshState();
  const { parsed, added, skipped } = await importInto(st, "nse_announcements_feed.xml", "NSE");
  assert.equal(parsed.format, "xml");
  assert.equal(parsed.detected, "NSE");
  assert.equal(added.length, 6);
  assert.equal(skipped.length, 0);
  const lt = added[0];
  assert.equal(lt.source_name, "NSE");
  assert.equal(lt.company.symbol, "LT");
  assert.equal(lt.symbol_status, "verified");
  assert.equal(lt.published_at, "2026-12-11T17:05:40+05:30");
  assert.equal(lt.source_url, "https://nsearchives.nseindia.com/corporate/LT_11122026170531_Order_example.pdf");
  assert.ok(lt.source_headline.startsWith("Award of Order / Receipt of Order"));
  assert.deepEqual(lt.categories, ["Orders and Contracts"]);
  assert.equal(lt.origin.input, "feed:nse");
  for (const it of added) {
    assert.equal(it.state, "pending");
    assert.equal(it.kind, "exchange_announcement");
    assert.equal(it.stream, "corporate_announcements");
    assert.ok(["review", "blocked"].includes(it.rights.status));
    assert.equal(it.rights_review, null);
    assert.equal(it.approved_at, null);
    assert.ok(it.problems.some((p) => p.startsWith("summary_missing")), "a summary is always required");
    assert.deepEqual(NA.items.checkItem(it), []);
  }
  assert.equal(added[1].rights.status, "blocked");                  // no link in the feed
  assert.ok(added[1].problems.some((p) => p.startsWith("link_missing")));
  assert.equal(added[3].symbol_status, "candidates");                // no symbol in the description: pick from candidates
  assert.equal(added[3].symbol_candidates[0].symbol, "RELIANCE");
  assert.ok(added[4].routine);                                       // trading-window closure tagged routine
  assert.equal(added[5].duplicates[0].id, lt.id);                    // same link listed twice
  assert.equal(added[5].duplicates[0].reason, "same_link");
  assert.deepEqual(NA.state.queue(st), []);                          // nothing is approved
});

test("NSE saved page: the announcements table is read; scripts, iframes and images in the page are ignored", async () => {
  const st = freshState();
  const { parsed, added } = await importInto(st, "nse_announcements_page.html", "NSE");
  assert.equal(parsed.format, "html-table");
  assert.deepEqual(added.map((x) => x.company && x.company.symbol), ["HAL", "ITC", "TATASTEEL"]);
  assert.equal(added[0].source_headline, "Receipt of Order");
  assert.equal(added[0].published_at, "2026-12-10T20:01:14+05:30");
  assert.equal(added[0].source_url, "https://nsearchives.nseindia.com/corporate/HAL_10122026200110_Order_example.pdf");
  assert.ok(added[0].source_text.includes("Ministry of Defence"));
  assert.deepEqual(added[1].categories, ["Dividends and Corporate Actions"]);
  assert.equal(added[2].source_url, "");
  for (const it of added) {
    assert.ok(!/tracker\.example|alert|window\.trackingId|ads\.example/.test(JSON.stringify(it)), "nothing from scripts, frames or images");
  }
});

test("BSE RSS sample: titles split into company, scrip code and subject; GMT and +0530 dates converted to IST; http links upgraded", async () => {
  const st = freshState();
  const { parsed, added } = await importInto(st, "bse_announcements_feed.xml", "BSE");
  assert.equal(parsed.detected, "BSE");
  assert.equal(added.length, 3);
  assert.equal(added[0].source_name, "BSE");
  assert.equal(added[0].source_headline, "Announcement under Regulation 30 (LODR)-Analyst / Investor Meet - Intimation");
  assert.equal(added[0].symbol_status, "candidates");
  assert.equal(added[0].symbol_candidates[0].symbol, "TITAN");
  assert.equal(added[0].published_at, "2026-12-11T18:20:15+05:30");
  assert.equal(added[1].published_at, "2026-12-10T20:01:14+05:30");          // 14:31:14 GMT
  assert.equal(added[2].source_url, "https://www.bseindia.com/xml-data/corpfiling/AttachLive/example-ril-0003.pdf");
  assert.ok(added[0].warnings.some((w) => w.includes("500114 is not an NSE symbol")));
  assert.ok(added[0].source_text.startsWith("Pursuant to Regulation 30"));    // CDATA read as text
  for (const it of added) assert.equal(it.rights.status, "review");
});

test("BSE saved page: announcement blocks with disseminated time and PDF link", async () => {
  const st = freshState();
  const { parsed, added } = await importInto(st, "bse_announcements_page.html", "BSE");
  assert.equal(parsed.format, "html-bse-blocks");
  assert.equal(added.length, 2);
  assert.equal(added[0].source_headline, "Board Meeting Outcome for Interim Dividend");
  assert.equal(added[0].published_at, "2026-12-10T14:02:14+05:30");
  assert.equal(added[0].source_url, "https://www.bseindia.com/xml-data/corpfiling/AttachLive/example-itc-0004.pdf");
  assert.equal(added[0].symbol_candidates[0].symbol, "ITC");
  assert.ok(!added[0].source_text.includes("Exchange Received Time"));
  assert.equal(added[1].symbol_candidates[0].symbol, "LT");
});

test("re-importing the same file adds nothing; the same filing from both exchanges is flagged as a duplicate once the symbol is picked", async () => {
  const st = freshState();
  await importInto(st, "nse_announcements_feed.xml", "NSE");
  const again = await importInto(st, "nse_announcements_feed.xml", "NSE");
  assert.equal(again.added.length, 0);
  assert.equal(again.skipped.length, 6);
  const bse = await importInto(st, "bse_announcements_page.html", "BSE");
  const lt = bse.added[1];
  const nseLt = st.items.find((x) => x.origin.input === "feed:nse" && x.company && x.company.symbol === "LT");
  const edited = await NA.state.edit(st, lt.id, { symbol: "LT", headline: nseLt.headline }, NOW);
  assert.ok(edited.duplicates.length >= 1, "same symbol + headline within 3 days");
});

test("the exchange chosen must match the file; a file that names no exchange is accepted with a warning", () => {
  assert.throws(() => NA.feeds.parse(sample("nse_announcements_feed.xml"), "BSE"), /exchange_mismatch/);
  assert.throws(() => NA.feeds.parse(sample("bse_announcements_feed.xml"), "NSE"), /exchange_mismatch/);
  assert.throws(() => NA.feeds.parse(sample("bse_announcements_feed.xml"), "MCX"), /choose NSE or BSE/);
  const r = NA.feeds.parse(enc(rss(item("ABC Ltd", "", "Updates", "11-Dec-2026 10:00:00"), "Announcements")), "NSE");
  assert.ok(r.warnings[0].includes("does not name its exchange"));
});

test("Atom feeds are read", () => {
  const atom = `<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>NSE News</title>
    <entry><title>ITC Limited</title><link href="https://nsearchives.nseindia.com/corporate/ITC_x.pdf"/><summary>ITC : Outcome of Board Meeting</summary><updated>2026-12-10T08:35:00Z</updated></entry></feed>`;
  const r = NA.feeds.parse(enc(atom), "NSE");
  assert.equal(r.records.length, 1);
  assert.equal(r.records[0].symbol, "ITC");
  assert.equal(r.records[0].source_url, "https://nsearchives.nseindia.com/corporate/ITC_x.pdf");
  assert.equal(r.records[0].published_at, "2026-12-10T14:05:00+05:30");
});

test("long descriptions are cut to 1,000 characters; subjects to 200; the full filing is never stored", () => {
  const long = "LT : " + "Award of order details. ".repeat(80);
  const r = NA.feeds.parse(enc(rss(item("Larsen &amp; Toubro Limited", "", long, "11-Dec-2026 10:00:00"))), "NSE");
  assert.ok(r.records[0].source_headline.length <= 200);
  assert.ok(r.records[0].source_text.length <= 1000);
  assert.ok(r.records[0].warnings.some((w) => w.includes("shortened")));
});

// ------------------------------------------------------------------------------------------------ import: hostile and malformed files
test("refused: DOCTYPE / ENTITY (XXE, billion laughs), binary, ZIP/Office, empty, oversized, too many records, unknown formats", () => {
  const cases = [
    [`<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY x SYSTEM "file:///c:/windows/win.ini">]><rss><channel><item><title>&x;</title></item></channel></rss>`, /unsafe_xml/],
    [`<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;">]><rss><channel><item><title>&lol2;</title></item></channel></rss>`, /unsafe_xml/],
    [new Uint8Array([0x3c, 0x72, 0x73, 0x73, 0x00, 0x01, 0x02]), /not_text/],
    [new Uint8Array([0x50, 0x4b, 0x03, 0x04, 0x14, 0x00]), /not_text/],
    [new Uint8Array([]), /empty/],
    [new Uint8Array(NA.feeds.MAX_BYTES + 1).fill(0x20), /too_large/],
    [enc(rss(item("A", "", "B", "11-Dec-2026 10:00:00").repeat(NA.feeds.MAX_RECORDS + 1))), /too_many_records/],
    [enc("just some text, not a feed"), /unknown_format/],
    [enc(`{"items": []}`), /unknown_format/],
    [enc(rss("")), /no_records/],
    [enc("<html><body><p>National Stock Exchange</p><table><tr><td>a</td></tr></table></body></html>"), /no_records/],
  ];
  for (const [data, re] of cases) assert.throws(() => NA.feeds.parse(typeof data === "string" ? enc(data) : data, "NSE"), re);
});

test("refused: text that is neither UTF-8 nor Windows-1252", () => {
  assert.throws(() => NA.feeds.parse(new Uint8Array([0x3c, 0x72, 0x73, 0x73, 0x3e, 0x81, 0x8d, 0x8f, 0x90, 0x9d]), "NSE"), /not_text/);
});

test("markup and script in feed text become plain text; javascript:, data: and http(s) non-exchange http links are dropped", async () => {
  const evil = rss(
    item("&lt;img src=x onerror=alert(1)&gt;Evil Co", "javascript:alert(1)", "LT : &lt;script&gt;alert(2)&lt;/script&gt;Award of Order", "11-Dec-2026 10:00:00") +
    item("<![CDATA[<b>Bold</b> Co]]>", "data:text/html,<script>alert(3)</script>", "<![CDATA[<script>alert(4)</script>Receipt of order]]>", "11-Dec-2026 11:00:00") +
    item("Plain Co", "http://evil.example/x.pdf", "Updates", "11-Dec-2026 12:00:00"));
  const r = NA.feeds.parse(enc(evil), "NSE");
  const blob = JSON.stringify(r.records);
  assert.ok(!/<script|<img|onerror=|<b>/i.test(blob), blob);
  assert.deepEqual(r.records.map((d) => d.source_url), ["", "", ""]);
  assert.ok(r.records.every((d) => d.warnings.some((w) => w.includes("dropped") || w.includes("no link"))));
  const st = freshState();
  const res = await NA.state.addDrafts(st, r.records, NOW);
  for (const it of res.added) {
    assert.ok(!NA.text.hasHtml(it.source_headline), it.source_headline);
    assert.equal(it.state, "pending");
  }
});

test("symbols that do not have NSE symbol shape are ignored, never trusted", () => {
  const r = NA.feeds.parse(enc(rss(item("X", "", "lt; drop table : Award", "11-Dec-2026 10:00:00") + `<item><title>Y</title><symbol>LT' OR 1=1</symbol><pubDate>11-Dec-2026 10:00:00</pubDate></item>`)), "NSE");
  assert.equal(r.records[0].symbol, "");
  assert.equal(r.records[1].symbol, "");
});

test("an unreadable or future date is a problem on the item, not a crash", async () => {
  const r = NA.feeds.parse(enc(rss(item("A Co", "", "Updates", "sometime") + item("B Co", "", "Updates", "31-Dec-2030 10:00:00"))), "NSE");
  assert.equal(r.records[0].published_at, null);
  const st = freshState();
  const res = await NA.state.addDrafts(st, r.records, NOW);
  assert.ok(res.added[0].problems.some((p) => p.startsWith("publication_date_missing")));
  assert.ok(res.added[1].problems.some((p) => p.startsWith("publication_in_future")));
});

test("the parser never uses DOM parsing, innerHTML, eval or network APIs", () => {
  const src = fs.readFileSync(path.join(WEB, "src", "core.js"), "utf8");
  for (const bad of [/DOMParser/, /innerHTML/, /outerHTML/, /insertAdjacentHTML/, /document\.write/, /\beval\s*\(/, /new Function\s*\(/,
    /\bfetch\s*\(/, /XMLHttpRequest/, /WebSocket/, /EventSource/, /navigator\.sendBeacon/, /\bimport\s*\(/, /importScripts/, /new Worker/]) {
    assert.ok(!bad.test(src), "core.js uses " + bad);
  }
});

// ------------------------------------------------------------------------------------------------ never auto-approve; manual rights review
test("imported items never approve or publish themselves; Review items need the rights tick; edits return approved items to pending", async () => {
  const st = freshState();
  const { added } = await importInto(st, "nse_announcements_page.html", "NSE");
  const hal = added[0];
  assert.throws(() => NA.state.approve(st, hal.id, true), /summary_missing/);
  await NA.state.edit(st, hal.id, { summary: "Hindustan Aeronautics said it received an order from the Ministry of Defence, per its filing." }, NOW);
  assert.throws(() => NA.state.approve(st, hal.id, false), /rights_review_needed/);
  NA.state.approve(st, hal.id, true, "checked NSE terms", NOW);
  assert.equal(NA.state.queue(st).length, 1);
  await NA.state.edit(st, hal.id, { headline: "HAL receives a defence order" }, NOW);
  assert.equal(NA.state.find(st, hal.id).state, "pending");
  assert.equal(NA.state.queue(st).length, 0);
  assert.equal(NA.state.counts(st).published, 0);
});

test("the publishing preview holds public fields only", async () => {
  const st = freshState();
  const { added } = await importInto(st, "nse_announcements_page.html", "NSE");
  await NA.state.edit(st, added[1].id, { summary: "ITC said its board approved an interim dividend; the record date is in the filing.", note: "PRIVATE-NOTE" }, NOW);
  NA.state.approve(st, added[1].id, true, "PRIVATE-REVIEW", NOW);
  const recs = NA.state.publicPreview(st);
  assert.equal(recs.length, 1);
  assert.deepEqual(Object.keys(recs[0]), NA.items.PUBLIC_FIELDS);
  const blob = JSON.stringify(recs);
  for (const s of ["PRIVATE-NOTE", "PRIVATE-REVIEW", "source_text", "rights", "Ministry"]) assert.ok(!blob.includes(s), s);
  for (const k of NA.items.PRIVATE_ONLY) assert.ok(NA.items.validatePublic({ ...recs[0], [k]: "x" }).length, k);
});

// ------------------------------------------------------------------------------------------------ vault
test("vault: round trip, wrong password, tampering, wrong format, no plain text in the file", async () => {
  const st = freshState();
  await importInto(st, "nse_announcements_feed.xml", "NSE");
  const key = await NA.vault.createKey(PW);
  const text = await NA.vault.seal(key, st);
  for (const s of ["Larsen", "Award of Order", "nsearchives", "TITAN"]) assert.ok(!text.includes(s), s);
  const doc = JSON.parse(text);
  assert.equal(doc.kdf.iterations, 600000);
  assert.equal(doc.kdf.name, "PBKDF2");
  const opened = await NA.vault.open(text, PW);
  assert.equal(opened.state.items.length, 6);
  await assert.rejects(NA.vault.open(text, "wrong password 123"), /wrong password or damaged/);
  const ct = NA.vault._unb64(doc.data.ciphertext); ct[10] ^= 1;
  for (const t of [{ ...doc, data: { ...doc.data, ciphertext: NA.vault._b64(ct) } }, { ...doc, created_at: "2020-01-01T00:00:00+05:30" },
    { ...doc, kdf: { ...doc.kdf, iterations: 600001 } }]) {
    await assert.rejects(NA.vault.open(JSON.stringify(t), PW), /cannot open/);
  }
  await assert.rejects(NA.vault.open(JSON.stringify({ ...doc, kdf: { ...doc.kdf, iterations: 1000 } }), PW), /unsupported/);
  await assert.rejects(NA.vault.open("not json", PW), /not a News Admin vault/);
  await assert.rejects(NA.vault.open(JSON.stringify({ format: "other" }), PW), /not a News Admin vault/);
});

test("vault: fresh nonce each save; password change; weak passwords refused", async () => {
  const st = freshState();
  const key = await NA.vault.createKey(PW);
  const a = JSON.parse(await NA.vault.seal(key, st)), b = JSON.parse(await NA.vault.seal(key, st));
  assert.notEqual(a.data.iv, b.data.iv);
  const old = await NA.vault.seal(key, st);
  const key2 = await NA.vault.rewrap(PW, key, "another long password 77", old);
  const nu = await NA.vault.seal(key2, st);
  await assert.rejects(NA.vault.open(nu, PW), /wrong password/);
  assert.equal((await NA.vault.open(nu, "another long password 77")).state.items.length, 0);
  assert.equal((await NA.vault.open(old, PW)).state.items.length, 0);           // older files keep the old password
  await assert.rejects(NA.vault.rewrap("wrong password 123", key, "another long password 77", old), /wrong password/);
  for (const weak of ["short", "aaaaaaaaaaaaaaaa", "abababababababab"]) await assert.rejects(NA.vault.createKey(weak));
});

test("vault: a state with a malformed item or directory is refused on open", async () => {
  const key = await NA.vault.createKey(PW);
  const st = freshState();
  st.items.push({ id: "bad" });
  await assert.rejects(NA.vault.open(await NA.vault.seal(key, st), PW), /malformed item/);
  const st2 = NA.state.empty(); st2.directory = { schema_version: 1, kind: "stock_directory", symbols: [{ symbol: "x", isin: "y", name: "z" }] };
  await assert.rejects(NA.vault.open(await NA.vault.seal(key, st2), PW));
});

// ------------------------------------------------------------------------------------------------ the built HTML file
const HTML = fs.readFileSync(path.join(WEB, "StockLensNewsAdmin.html"), "utf8");

test("built page is up to date with its sources", () => {
  const { build } = require(path.join(WEB, "build.js"));
  assert.equal(HTML, build());
});

test("built page: strict CSP allowing only its own inline script and style (by hash), no connections", () => {
  const m = HTML.match(/<meta http-equiv="Content-Security-Policy" content="([^"]+)">/);
  assert.ok(m, "CSP meta present");
  const csp = m[1];
  for (const d of ["default-src 'none'", "connect-src 'none'", "img-src 'none'", "frame-src 'none'", "object-src 'none'", "worker-src 'none'", "form-action 'none'", "base-uri 'none'"])
    assert.ok(csp.includes(d), d);
  assert.ok(!/unsafe-inline|unsafe-eval|https?:|data:|blob:|\*/.test(csp), "no wildcards, hosts or unsafe keywords");
  const scripts = [...HTML.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/g)];
  assert.equal(scripts.length, 1);
  assert.equal(scripts[0][1].trim(), "", "no src attribute");
  const styles = [...HTML.matchAll(/<style>([\s\S]*?)<\/style>/g)];
  assert.equal(styles.length, 1);
  const h = (s) => "'sha256-" + crypto.createHash("sha256").update(s, "utf8").digest("base64") + "'";
  assert.ok(csp.includes("script-src " + h(scripts[0][2])));
  assert.ok(csp.includes("style-src " + h(styles[0][1])));
});

test("built page: no external resources, no inline handlers, no HTML injection sinks, no network or storage APIs", () => {
  assert.ok(!/<(link|img|iframe|object|embed|base|form)\b/i.test(HTML.replace(/<script>[\s\S]*<\/script>/, "")), "no external-resource elements in the markup");
  assert.ok(!/\son[a-z]+\s*=/i.test(HTML.replace(/<script>[\s\S]*<\/script>/, "")), "no inline event handlers");
  const js = HTML.match(/<script>([\s\S]*)<\/script>/)[1];
  for (const bad of [/innerHTML/, /outerHTML/, /insertAdjacentHTML/, /document\.write/, /\beval\s*\(/, /new Function/, /\bfetch\s*\(/, /XMLHttpRequest/,
    /WebSocket/, /EventSource/, /sendBeacon/, /localStorage/, /sessionStorage/, /indexedDB/, /document\.cookie/, /serviceWorker/, /window\.open/, /\.src\s*=/, /location\s*=/])
    assert.ok(!bad.test(js), "page script uses " + bad);
  assert.ok(!/https?:\/\/(?!nsearchives\.nseindia|archives\.nseindia|www\.nseindia|www\.bseindia|bseindia\.com|nseindia|pib\.|www\.google|news\.google|l\.facebook|lm\.facebook|out\.reddit)[a-z]/i.test(js.replace(/"https:\/\/"/g, "")),
    "the script holds no addresses to contact (only host names used to classify links)");
});

test("samples are marked synthetic", () => {
  for (const f of fs.readdirSync(SAMPLES)) assert.ok(/SAMPLE/.test(fs.readFileSync(path.join(SAMPLES, f), "utf8")), f);
});
