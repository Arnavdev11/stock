// Run: node tests/test_news_editions_view.js   (no network, no browser; stubs the DOM and fetch; calls python3 once to build the display file)
// Tests how the news page shows the signed daily editions (out/news_editions.json), using the REAL display file that the build step
// (news_feed/edition_feed.py) writes from the Phase 1-signed fixtures in tests/fixtures/news_feed (throwaway test keys):
//   - every item is shown as text, exactly as signed, in its section, newest edition first and items in signed order;
//   - anything that is not exactly a display item (unknown section, wrong position, extra field, unsafe character, edition outside
//     the 30-day window, duplicate date, other format) is dropped;
//   - HTML in the signed text is escaped; the existing publication file and the editions file are combined; empty state when neither.
const fs = require("fs"), assert = require("assert"), cp = require("child_process"), path = require("path"), os = require("os");
const ROOT = path.join(__dirname, "..");
const html = fs.readFileSync(ROOT + "/index.html", "utf8");
const TAG = '<script type="module" id="stocklens-announcements">';
const code = (html.split(TAG)[1] || "").split("</script>")[0];
const searchCode = (html.split('<script type="module" id="stocklens-search">')[1] || "").split("</script>")[0];
let checks = 0;
const eq = (a, b, m) => { checks++; assert.deepStrictEqual(a, b, m); }, ok = (c, m) => { checks++; assert.ok(c, m); },
      re = (s, r, m) => { checks++; assert.match(s, r, m); }, no = (s, r, m) => { checks++; assert.doesNotMatch(s, r, m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const clone = (x) => JSON.parse(JSON.stringify(x));

// ---------- the real display file, written by the build step from Phase 1-signed fixtures ----------
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "news-ed-view-"));
const run = cp.spawnSync("python3", ["-m", "news_feed.edition_feed", "decide", "--allow-test-keys", "--trust", "tests/fixtures/news_feed/trust-test-key-A.json",
  "--feed-dir", "tests/fixtures/news_feed/feed2", "--previous-status", "absent", "--display-approved", "true", "--out", tmp, "--now", "2026-12-18T12:00:00+05:30"],
  { cwd: ROOT, encoding: "utf8" });
eq(run.status, 0, "the build step ran: " + run.stderr);
const ED = JSON.parse(fs.readFileSync(path.join(tmp, "news_editions.json"), "utf8"));
fs.rmSync(tmp, { recursive: true, force: true });
eq(ED.format, "stocklens-news-editions-display", "a display file"); eq(ED.editions.map((e) => e.edition_date), ["2026-12-18", "2026-12-17", "2026-12-16"], "three editions");
const NOW = new Date("2026-12-18T12:00:00+05:30");

// ---------- the module's pure API ----------
global.window = { location: { hash: "" }, addEventListener() {}, scrollTo() {} };
global.document = { getElementById: () => null, querySelector: () => null, body: { classList: { add() {}, remove() {} } } };
(0, eval)(code);
const N = window.SLNews;
eq(N.EFILE, "out/news_editions.json", "the editions file is same-origin");

// ---------- the 14 detailed Admin categories route to the 11 website sections ----------
const route = (category, headline) => N.sectionKeyOf({ categories: [category], headline, summary: "" });
eq(route("Financial Results", "Quarterly results announced"), "other", "financial results use Other Corporate Announcements");
eq(route("Orders and Contracts", "Company receives a major order"), "order-wins", "orders route to Order Wins");
eq(route("Acquisitions and Mergers", "Company acquired a controlling stake"), "acquisitions", "acquisitions stay separate from mergers");
eq(route("Acquisitions and Mergers", "Company announces a merger"), "mergers", "mergers stay separate from acquisitions");
eq(route("Acquisitions and Mergers", "Material corporate update"), "other", "ambiguous acquisition or merger goes to Other");
eq(route("Acquisitions and Mergers", "Company acquisition and merger proposal"), "other", "mixed acquisition and merger wording goes to Other");
eq(route("Fundraising", "Company completes a QIP"), "fundraising", "fundraising routes correctly");
eq(route("Dividends and Corporate Actions", "Board recommends dividend"), "other", "dividends use Other Corporate Announcements");
eq(route("Insider and Promoter Transactions", "Promoter share purchase disclosed"), "other", "insider transactions use Other Corporate Announcements");
eq(route("Credit Ratings", "Credit rating upgraded"), "credit-ratings", "credit ratings route correctly");
eq(route("Management Changes", "New CEO appointed"), "management-changes", "management changes route correctly");
eq(route("Capex and Expansion", "New plant expansion announced"), "other", "capex uses Other Corporate Announcements");
eq(route("Legal and Regulatory", "Regulatory order received"), "other", "legal and regulatory items use Other Corporate Announcements");
eq(route("Bulk and Block Deals", "Bulk deal disclosed"), "other", "bulk deals use Other Corporate Announcements");
eq(route("Bulk and Block Deals", "Block deal disclosed"), "other", "block deals use Other Corporate Announcements");
eq(route("Bulk and Block Deals", "Shares traded between investors"), "other", "ambiguous bulk or block deal goes to Other");
eq(route("Bulk and Block Deals", "Bulk and block deal disclosed"), "other", "mixed bulk and block wording goes to Other");
eq(route("Government and Policy", "Government policy update"), "other", "government and policy use Other Corporate Announcements");
eq(route("Economy and Markets", "Inflation data released"), "other", "economy and markets use Other Corporate Announcements");
eq(route("Other Material Announcements", "Material announcement"), "other", "other announcements use the Other section");
const list = N.prepareEditions(ED, NOW);
eq(list.length, 6, "one card per signed item (3 + 1 + 2)");
eq(list.map((x) => x.e.edition_date), ["2026-12-18", "2026-12-18", "2026-12-18", "2026-12-17", "2026-12-16", "2026-12-16"], "newest edition first");
eq(list.slice(0, 3).map((x) => x.e.position), [1, 2, 3], "items in their signed order");
eq(list.slice(0, 3).map((x) => x.section), ["fundraising", "management-changes", "order-wins"], "each item in its section");
const signed = ED.editions.flatMap((e) => JSON.parse(e.signed_edition).payload.items.map((i) => i.text));
eq(list.map((x) => x.e.text).sort(), signed.sort(), "every shown text is exactly a signed text");

// ---------- rendering: text only, escaped ----------
const all = N.prepareAll(null, ED, NOW);
eq(all.length, 6, "with no publication file the editions alone are shown");
const page = N.build("ready", all, "all", "");
re(page, /&lt;b&gt;not bold&lt;\/b&gt; &amp; &#39;quoted&#39;/, "HTML in signed text is shown as text");
no(page, /<b>not bold<\/b>/, "never as markup");
re(page, /₹50 Cr/, "rupee sign kept"); re(page, /data-news-edition="2026-12-18-1"/, "cards are identified by date and position");
re(page, /Daily edition/, "labelled as the daily edition");
re(page, /Daily-edition items are the exact signed text/, "the intro says edition items are signed text without a source link");
no(N.build("ready", N.prepare(null, NOW) || [], "all", ""), /Daily-edition items/, "a page without editions keeps the original intro"); no(page, /href="https?:/, "no outside link on an edition card");
eq((N.body(all, "fundraising", "").match(/data-news-edition=/g) || []).length, 1, "the section filter works");
eq((N.body(all, "all", "zeta").match(/data-news-edition=/g) || []).length, 1, "search finds signed text");
eq(N.counts(all)["order-wins"], 2, "counts per section");
eq(N.prepareAll(null, null, NOW), null, "neither file: the empty state");
re(N.build("none", [], "all", ""), /No corporate announcements have been published yet/, "the empty state text");

// ---------- anything that is not exactly a display item is dropped ----------
const one = (mut) => { const d = clone(ED); mut(d); return N.prepareEditions(d, NOW); };
eq(one((d) => { d.format = "x"; }), null, "another format: nothing");
eq(one((d) => { d.version = 2; }), null, "another version: nothing");
eq(one((d) => { d.editions[0].items[0].section = "unknown-section"; }).length, 3, "an unknown section drops that whole edition");
eq(one((d) => { d.editions[0].items[1].position = 5; }).length, 3, "a wrong position drops that edition");
eq(one((d) => { d.editions[0].items[0].href = "https://x"; }).length, 3, "an extra field drops that edition");
eq(one((d) => { d.editions[0].items[0].text = "evil \u202e text"; }).length, 3, "a bidi override drops that edition");
eq(one((d) => { d.editions[0].items[0].text = "line\nbreak"; }).length, 3, "a line break drops that edition");
eq(one((d) => { d.editions[0].items[0].text = " padded"; }).length, 3, "edge spaces drop that edition");
eq(one((d) => { d.editions[1].edition_date = "2026-12-18"; }).length, 5, "a duplicate date: only the first is kept");
eq(one((d) => { d.editions[2].edition_date = "2026-10-01"; }).length, 4, "an edition outside the 30-day window is dropped");
eq(one((d) => { d.editions[0].edition_date = "2026-12-25"; }).length, 3, "an edition dated too far ahead is dropped");
eq(one((d) => { d.editions = new Array(40).fill(d.editions[0]); }), null, "too many editions: nothing");

// ---------- loading: two same-origin files, combined ----------
(async () => {
  const kids = [], fetched = [], listeners = {};
  const parentW = { insertBefore: (c) => { c.parentNode = parentW; kids.push(c); return c; } }, detail = { id: "detail", parentNode: parentW };
  const mkEl = () => ({ setAttribute() {}, addEventListener() {}, querySelector: () => null, innerHTML: "" });
  global.window = { location: { hash: "#news" }, addEventListener: (t, f) => { (listeners[t] = listeners[t] || []).push(f); }, scrollTo() {} };
  global.document = { body: { classList: { add() {}, remove() {} } }, head: { appendChild() {} }, getElementById: (i) => (i === "detail" ? detail : null), querySelector: () => null, createElement: mkEl };
  global.fetch = async (u, o) => { fetched.push(u); return u === "out/news_editions.json" ? { ok: true, json: async () => clone(ED) } : { ok: false, json: async () => null }; };
  const RealDate = Date; global.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [NOW.getTime()])); } static now() { return NOW.getTime(); } };
  (0, eval)(searchCode); (0, eval)(code);
  await sleep(30);
  global.Date = RealDate;
  eq(fetched.sort(), ["out/news.json", "out/news_editions.json"], "it reads exactly the two same-origin files");
  const v = kids.find((k) => k.id === "newsView");
  eq(((v && v.innerHTML) || "").match(/data-news-edition=/g).length, 6, "the page shows the six signed items");
  console.log("News editions view tests passed (" + checks + " checks)");
})().catch((e) => { console.error(e); process.exit(1); });
