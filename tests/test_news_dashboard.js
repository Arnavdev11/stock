// Run: node tests/test_news_dashboard.js   (no network, no browser; stubs the DOM and fetch; calls python3 once to check the fixtures against the News Admin's own schema)
// Tests the Corporate News & Announcements dashboard (module stocklens-announcements, route #news[=SECTION]):
//   - it reads ONLY the same-origin out/news.json and out/news_editions.json (files the website build writes only after verification AND only while
//     the display gate is open; the signed daily editions are tested in tests/test_news_editions_view.js);
//   - every record is re-checked against the 13-field public schema, and anything else is dropped (agreement with news_admin/schema.py validate_public is checked);
//   - corporate announcements only, last 30 days, newest first, no duplicates (same id or same link), one section each, with the keyword splits;
//   - the 11 sections and the All News filter, the company search, the empty state when nothing is published (today: no file);
//   - text is escaped, links are https only and open without a referrer;
//   - the safety state of the repository is unchanged: no news_trust.json, the display gate is "false" in both workflows.
const fs = require("fs"), assert = require("assert"), cp = require("child_process"), path = require("path");
const ROOT = path.join(__dirname, "..");
const html = fs.readFileSync(ROOT + "/index.html", "utf8");
const TAG = '<script type="module" id="stocklens-announcements">';
const code = (html.split(TAG)[1] || "").split("</script>")[0];
const searchCode = (html.split('<script type="module" id="stocklens-search">')[1] || "").split("</script>")[0];
let checks = 0;
const eq = (a, b, m) => { checks++; assert.deepStrictEqual(a, b, m); }, ok = (c, m) => { checks++; assert.ok(c, m); },
      re = (s, r, m) => { checks++; assert.match(s, r, m); }, no = (s, r, m) => { checks++; assert.doesNotMatch(s, r, m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const text = (h) => h.replace(/<[^>]+>/g, " ").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/\s+/g, " ").trim();
eq(html.split(TAG).length, 2, "exactly one announcements module"); ok(code.length > 5000, "and it has code");

// ---------- fixtures ----------
let n = 0;
const id = () => "n_" + (++n).toString(16).padStart(20, "0");
const rec = (o = {}) => Object.assign({ schema_version: 1, id: id(), stream: "corporate_announcements", headline: "Company wins an order", summary: "The company said it received an order worth Rs 500 crore from a state utility.",
  categories: ["Orders and Contracts"], company: "Tata Consultancy Services Ltd", symbol: "TCS", source_name: "NSE", source_type: "exchange_filing", url: "https://www.nseindia.com/a/" + n,
  published_at: "2026-12-10T10:15:00+05:30", approved_at: "2026-12-10T18:00:00+05:30" }, o);
const env = (items, o = {}) => Object.assign({ format: "stocklens-news-publication", version: 1, payload: { items }, payload_sha256: "x", signature: "x", public_key: "x" }, o);
const NOW = new Date("2026-12-13T12:00:00+05:30");

// ---------- load the module's pure API ----------
const mkEnv = () => { global.window = { location: { hash: "" }, addEventListener() {}, scrollTo() {} }; global.document = { getElementById: () => null, querySelector: () => null, body: { classList: { add() {}, remove() {} } } }; global.fetch = async () => ({ ok: false }); };
mkEnv(); (0, eval)(code); const N = window.SLNews; ok(N && typeof N.prepare === "function", "the module exposes its API");
eq(N.FILE, "out/news.json", "the only file is the same-origin out/news.json"); eq(N.WINDOW_DAYS, 30, "30 days are shown");
eq(N.SECTIONS.map((s) => s.label), ["Order Wins", "Acquisitions", "Mergers", "Expansion & Capex", "Fundraising", "Management Changes", "Credit Rating Changes", "Bulk Deals", "Block Deals", "Insider Trading", "Other Corporate Announcements"], "the eleven sections, in the order asked for");

// ================= 1. record checks =================
const good = rec();
ok(N.valid(good), "a public record is valid");
ok(N.valid(rec({ published_at: "2026-12-10" })), "a date-only publication date is valid");
ok(N.valid(rec({ source_type: "company_release" })), "a company release is valid");
ok(N.valid(rec({ symbol: "M&M", company: "Mahindra & Mahindra" })), "a symbol with & is valid");
ok(N.valid(rec({ symbol: "500325", company: "Reliance" })), "an all-digit code is valid (as in the News Admin)");
ok(N.valid(rec({ stream: "business_market_headlines", source_type: "media", symbol: null, company: null, categories: ["Economy and Markets"] })), "a headline record is a valid record (shown nowhere here)");
const BAD = {
  "extra field": (r) => { r.note = "private"; }, "missing field": (r) => { delete r.approved_at; }, "schema 2": (r) => { r.schema_version = 2; }, "bad id": (r) => { r.id = "n_xyz"; },
  "unknown stream": (r) => { r.stream = "rumours"; }, "stream/source mismatch": (r) => { r.source_type = "media"; }, "headline too long": (r) => { r.headline = "x".repeat(161); },
  "empty headline": (r) => { r.headline = "  "; }, "headline on two lines": (r) => { r.headline = "a\nb"; }, "summary too short": (r) => { r.summary = "Too short."; },
  "summary too long": (r) => { r.summary = "x".repeat(281); }, "summary on three lines": (r) => { r.summary = "line one is long enough\nline two\nline three"; },
  "control character": (r) => { r.summary = "A summary with a bell \u0007 character inside it."; }, "source name too long": (r) => { r.source_name = "x".repeat(81); },
  "no categories": (r) => { r.categories = []; }, "unknown category": (r) => { r.categories = ["Rumours"]; }, "duplicate category": (r) => { r.categories = ["Fundraising", "Fundraising"]; },
  "categories not a list": (r) => { r.categories = "Fundraising"; }, "symbol without company": (r) => { r.company = null; }, "corporate without symbol": (r) => { r.company = null; r.symbol = null; },
  "lower-case symbol": (r) => { r.symbol = "tcs"; }, "symbol with a dot": (r) => { r.symbol = "TCS.NS"; }, "company too long": (r) => { r.company = "x".repeat(121); },
  "http link": (r) => { r.url = "http://www.nseindia.com/a"; }, "javascript link": (r) => { r.url = "javascript:alert(1)"; }, "link with credentials": (r) => { r.url = "https://u:p@example.com/a"; },
  "link too long": (r) => { r.url = "https://example.com/" + "a".repeat(500); }, "bad date": (r) => { r.published_at = "10/12/2026"; }, "UTC date": (r) => { r.published_at = "2026-12-10T10:15:00Z"; },
  "approved date only": (r) => { r.approved_at = "2026-12-10"; }, "number headline": (r) => { r.headline = 5; } };
const badRecs = {};
for (const [k, f] of Object.entries(BAD)) { const r = JSON.parse(JSON.stringify(good)); f(r); badRecs[k] = r; ok(!N.valid(r), "refused: " + k); }
for (const x of [null, undefined, "x", 5, [], [good]]) ok(!N.valid(x), "refused: " + JSON.stringify(x));
// the same verdicts as the News Admin's own public-record validator
{
  const goods = [good, rec({ published_at: "2026-12-10" }), rec({ symbol: "M&M", company: "Mahindra & Mahindra" }), rec({ symbol: "500325", company: "Reliance" })];
  const pyBad = Object.entries(badRecs).filter(([k]) => !["empty headline"].includes(k));   // the page is stricter than the validator here (the News Admin trims text before it gets there)
  const input = JSON.stringify({ good: goods, bad: pyBad.map(([, r]) => r) });
  let out = null;
  try { out = JSON.parse(cp.execFileSync("python3", ["-c", "import json,sys\nsys.path.insert(0,'.')\nfrom news_admin.schema import validate_public as v\nd=json.load(sys.stdin)\nprint(json.dumps({'good':[v(r) for r in d['good']],'bad':[v(r) for r in d['bad']]}))"], { cwd: ROOT, input, encoding: "utf8" })); } catch (e) { out = null; }
  if (out) {
    out.good.forEach((p, i) => eq(p, [], "the News Admin accepts the valid fixture " + i));
    out.bad.forEach((p, i) => ok(p.length > 0, "the News Admin also refuses: " + pyBad[i][0]));
  } else console.log("(python3 with news_admin not available: schema agreement skipped)");
}

// ================= 2. the envelope =================
eq(N.itemsOf(env([good])), [good], "the publication's items");
for (const [k, d] of [["null", null], ["array", []], ["wrong format", env([good], { format: "stocklens-news-admin" })], ["version 2", env([good], { version: 2 })], ["no payload", { format: "stocklens-news-publication", version: 1 }], ["items not a list", env("x")]]) eq(N.itemsOf(d), null, "not a publication: " + k);
eq(N.prepare(null, NOW), null, "no file: nothing to show"); eq(N.prepare(env([]), NOW), [], "an empty publication: an empty list");

// ================= 3. what is shown =================
{
  const a = rec({ published_at: "2026-12-12T09:00:00+05:30" }), b = rec({ published_at: "2026-12-13T08:00:00+05:30", symbol: "INFY", company: "Infosys Ltd" }), c = rec({ published_at: "2026-12-11" });
  const old = rec({ published_at: "2026-11-12T11:00:00+05:30" }), edge = rec({ published_at: "2026-11-13T12:00:00+05:30" }), future = rec({ published_at: "2026-12-15T12:00:00+05:30" });
  const head = rec({ stream: "business_market_headlines", source_type: "media", symbol: null, company: null, categories: ["Economy and Markets"], published_at: "2026-12-13T09:00:00+05:30" });
  const dupId = Object.assign({}, a, { headline: "Same id again" }), dupLink = rec({ url: a.url.replace("www.nseindia.com", "WWW.NSEINDIA.COM") + "/", published_at: "2026-12-12T08:00:00+05:30" });
  const broken = Object.assign({}, b, { id: "n_" + "f".repeat(20), url: "http://x.example/a" });
  const list = N.prepare(env([c, old, a, head, b, edge, future, dupId, dupLink, broken]), NOW);
  eq(list.map((x) => x.r.id), [b.id, a.id, c.id, edge.id], "corporate only, last 30 days, newest first, each once");
  ok(!list.some((x) => x.r.id === head.id), "business and market headlines are not shown here"); ok(!list.some((x) => x.r.id === old.id), "older than 30 days: not shown");
  ok(!list.some((x) => x.r.id === future.id), "dated more than a day ahead: not shown"); eq(list.filter((x) => x.r.id === a.id).length, 1, "the same id is shown once");
  ok(!list.some((x) => x.r.id === dupLink.id), "the same link (host case, trailing slash) is the same announcement"); ok(!list.some((x) => x.r.id === broken.id), "an invalid record is dropped");
  const twice = N.prepare(env([a, b]), NOW), again = N.prepare(env([b, a]), NOW); eq(twice.map((x) => x.r.id), again.map((x) => x.r.id), "the file's order does not matter");
  const same = [rec({ published_at: "2026-12-12" }), rec({ published_at: "2026-12-12" })]; eq(N.prepare(env(same.slice().reverse()), NOW).map((x) => x.r.id), same.map((x) => x.id).sort(), "equal times: ordered by id, so the page is stable");
  const input = env([a, b]), snap = JSON.stringify(input); N.prepare(input, NOW); eq(JSON.stringify(input), snap, "the data read is never changed");
}

// ================= 4. sections =================
const sec = (cats, headline = "Company update", summary = "The company made an announcement to the exchanges today.") => N.sectionKeyOf(rec({ categories: cats, headline, summary }));
eq(sec(["Orders and Contracts"]), "order-wins", "orders -> Order Wins");
eq(sec(["Acquisitions and Mergers"], "Company to acquire a 51% stake in XYZ"), "acquisitions", "acquisition wording -> Acquisitions");
eq(sec(["Acquisitions and Mergers"], "Board approves merger with subsidiary"), "mergers", "merger -> Mergers");
eq(sec(["Acquisitions and Mergers"], "Board approves scheme", "The board approved a scheme of arrangement between the company and its unit."), "mergers", "scheme of arrangement -> Mergers");
eq(sec(["Acquisitions and Mergers"], "NCLT approves amalgamation"), "mergers", "amalgamation -> Mergers"); eq(sec(["Acquisitions and Mergers"], "Demerger of the cement unit"), "mergers", "demerger -> Mergers");
eq(sec(["Acquisitions and Mergers"], "Emerging markets acquisition"), "acquisitions", "'emerging' is not 'merge'");
eq(sec(["Capex and Expansion"]), "expansion-capex", "capex"); eq(sec(["Fundraising"]), "fundraising", "fundraising"); eq(sec(["Management Changes"]), "management-changes", "management");
eq(sec(["Credit Ratings"]), "credit-ratings", "ratings"); eq(sec(["Bulk and Block Deals"], "Bulk deal: fund buys 1% stake"), "bulk-deals", "bulk deal -> Bulk Deals");
eq(sec(["Bulk and Block Deals"], "Block deal: promoter sells 2%"), "block-deals", "block deal -> Block Deals"); eq(sec(["Bulk and Block Deals"], "Large trade", "Two block deals were reported on the exchange during the session."), "block-deals", "block deals in the summary");
eq(sec(["Insider and Promoter Transactions"]), "insider-trading", "insider"); for (const c of ["Financial Results", "Dividends and Corporate Actions", "Legal and Regulatory", "Other Material Announcements", "Government and Policy"]) eq(sec([c]), "other", c + " -> Other Corporate Announcements");
eq(sec(["Financial Results", "Orders and Contracts"]), "order-wins", "several categories: the first matching section, so it is shown once");
eq(sec(["Insider and Promoter Transactions", "Bulk and Block Deals"], "Promoter block deal"), "block-deals", "order of sections decides");

// ================= 5. routes =================
eq(N.parseHash("#news"), { key: "all" }, "#news: All News"); eq(N.parseHash("#news=order-wins"), { key: "order-wins" }, "a section"); eq(N.parseHash("#news=nope"), { key: "all" }, "an unknown section: All News");
for (const h of ["", "#", "#newsx", "#news=", "#news=Order-Wins", "#news=a&b", "#stock=TCS", "#compare-pick", "#home=overview"]) eq(N.parseHash(h), null, "not the news route: " + h);

// ================= 6. the page as drawn =================
const chips = (h) => [...h.matchAll(/data-news-filter="([^"]+)"[^>]*>([^<]+) <span>(\d+)<\/span>/g)].map((m) => [m[1], m[2].replace(/&amp;/g, "&"), +m[3]]);
const cards = (h) => [...h.matchAll(/data-news-id="([^"]+)"/g)].map((m) => m[1]);
const sections = (h) => [...h.matchAll(/data-news-section="([^"]+)"/g)].map((m) => m[1]);
let h = N.build("none", [], "all", "");
re(h, /<h2[^>]*>Corporate News &amp; Announcements<\/h2>/, "the page title"); re(h, /data-news-state="none">No corporate announcements have been published yet\. They appear here only after they have been approved and published\./, "nothing published: says so");
eq(chips(h).map((c) => c[1]), ["All News"].concat(N.SECTIONS.map((s) => s.label)), "All News and the eleven category filters at the top"); ok(chips(h).every((c) => c[2] === 0), "all counts are zero");
eq(sections(h), ["all"], "All News is one feed"); re(h, /No announcements in the last 30 days\./, "which is empty"); eq(cards(h), [], "no cards"); re(h, /aria-current="true">All News/, "All News is the current filter");
h = N.build("none", [], "fundraising", ""); eq(sections(h), ["fundraising"], "a filter shows only its section"); re(h, /data-news-filter="fundraising" aria-current="true"/, "and marks it");
eq(N.build("loading", [], "all", "").includes("Loading…"), true, "loading state");
{
  const items = [rec({ headline: "Wins <script>alert(1)</script> order", company: "A & B <Ltd>", symbol: "M&M", published_at: "2026-12-13T09:30:00+05:30" }),
    rec({ categories: ["Fundraising"], symbol: "INFY", company: "Infosys Ltd", published_at: "2026-12-12" }),
    rec({ categories: ["Bulk and Block Deals"], headline: "Block deal in ITC", symbol: "ITC", company: "ITC Ltd", published_at: "2026-12-11T15:00:00+05:30", url: "https://www.bseindia.com/x?a=1&b=2" })];
  const list = N.prepare(env(items), NOW); h = N.build("ready", list, "all", "");
  eq(cards(h), list.map((x) => x.r.id), "All News: all three cards in one feed, newest first, whatever their category"); eq(sections(h), ["all"], "one feed");
  eq([...h.matchAll(/<span class="nw-cat">([^<]+)<\/span>/g)].map((m) => m[1]), ["Order Wins", "Fundraising", "Block Deals"], "each card names its category");
  for (const k of N.SECTIONS.map((x) => x.key)) { const b = N.body(list, k, ""); eq(sections(b), [k], k + ": a filter shows its section only"); ok(cards(b).every((cid) => list.find((x) => x.r.id === cid).section === k), k + ": with only its cards"); } eq(chips(h).find((c) => c[0] === "all")[2], 3, "All News count");
  eq(chips(h).filter((c) => c[2]).map((c) => c[0]), ["all", "order-wins", "fundraising", "block-deals"], "per-category counts");
  no(h, /<script>/, "a headline is never markup"); re(h, /Wins &lt;script&gt;alert\(1\)&lt;\/script&gt; order/, "it is escaped text"); re(h, /<b>A &amp; B &lt;Ltd&gt;<\/b> <span class="nw-sym">M&amp;M<\/span>/, "company name and NSE symbol, escaped");
  re(h, /<a href="#stock=M%26M" data-news-stock="M&amp;M">/, "the company links to its stock page"); re(h, /<time datetime="2026-12-13T09:30:00\+05:30">13 Dec 2026, 09:30 am IST<\/time>/i, "date and time in IST");
  re(h, /<time datetime="2026-12-12">12 Dec 2026<\/time>/, "a date-only item shows no time"); re(h, /<span class="nw-cat">Order Wins<\/span>/, "the category is shown on the card");
  re(h, /<p class="nw-sum">The company said it received an order worth Rs 500 crore from a state utility\.<\/p>/, "the short summary");
  re(h, /<a href="https:\/\/www\.bseindia\.com\/x\?a=1&amp;b=2" target="_blank" rel="noopener noreferrer nofollow" referrerpolicy="no-referrer">Original source: NSE ↗<\/a>/, "the original source link: https, new tab, no referrer, no opener");
  eq((h.match(/ href="(?!#|https:\/\/)/g) || []).length, 0, "every link is in-page or https");
  re(h, /data-news-search="1"[^>]*placeholder="Company name or NSE symbol"/, "a company search box"); re(h, /Information only, not advice\./, "neutral note");
  const only = (q) => cards(N.body(list, "all", q));
  eq(only("infosys"), [list[1].r.id], "search by company name"); eq(only("ITC"), [list[2].r.id], "search by symbol"); eq(only("m&m"), [list[0].r.id], "a symbol with &");
  eq(only(""), list.map((x) => x.r.id), "an empty search shows everything"); eq(only("zzz"), [], "no match"); re(N.body(list, "all", "zz<b>"), /No announcement in the last 30 days for “zz&lt;b&gt;”\./, "says so, escaped");
  eq(cards(N.body(list, "fundraising", "")), [list[1].r.id], "a filter shows its cards only"); eq(cards(N.body(list, "fundraising", "itc")), [], "filter and search combine");
  re(N.body(list, "mergers", ""), /No mergers in the last 30 days\./, "an empty section says so");
  const ids = cards(N.build("ready", N.prepare(env(items.concat(items)), NOW), "all", "")); eq(ids.length, new Set(ids).size, "no announcement is ever shown twice");
}

// ================= 7. in the page =================
function boot(hash, { file = undefined, status = 200 } = {}) {
  const fetched = [], listeners = {}, classes = new Set(), headNodes = [], kids = [];
  const mkEl = (tag) => { const e = { tag, id: "", attrs: {}, parentNode: null, _h: "", log: [], body: { innerHTML: "" }, search: null,
    set innerHTML(v) { e._h = v; e.log.push(v); e.body = { _b: (v.split('<div data-news-body="1">')[1] || ""), set innerHTML(x) { this._b = x; }, get innerHTML() { return this._b; } }; e.search = /data-news-search="1"/.test(v) ? { value: "", getAttribute: (k) => (k === "data-news-search" ? "1" : null) } : null; },
    get innerHTML() { return e._h; }, setAttribute(k, v) { e.attrs[k] = v; }, addEventListener(t, f) { (e.l = e.l || {})[t] = f; }, textContent: "",
    querySelector: (s) => (s === "[data-news-body]" ? e.body : null) }; return e; };
  const parentW = { insertBefore: (c) => { c.parentNode = parentW; kids.push(c); return c; } }, detail = { id: "detail", parentNode: parentW };
  global.window = { location: { hash }, addEventListener: (t, f) => { (listeners[t] = listeners[t] || []).push(f); }, scrollTo() {} };
  global.document = { body: { classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c) } }, head: { appendChild: (x) => headNodes.push(x) }, getElementById: (i) => (i === "detail" ? detail : null), querySelector: () => null, createElement: mkEl };
  global.fetch = async (u, o) => { fetched.push([u, o]); if (file === "reject") throw new Error("net"); return { ok: file !== undefined && status === 200, json: async () => JSON.parse(JSON.stringify(file)) }; };
  (0, eval)(searchCode); (0, eval)(code);
  const view = () => kids.find((k) => k.id === "newsView");
  return { fetched, classes, headNodes, view, html: () => (view() || {}).innerHTML || "", go: async (h2) => { window.location.hash = h2; (listeners.hashchange || []).forEach((f) => f()); await sleep(20); } };
}
(async () => {
  let t = boot(""); await sleep(20);
  eq(t.fetched.length, 0, "nothing is requested until the news page is opened"); ok(!t.view(), "and nothing is added to the page");
  await t.go("#stock=TCS"); eq(t.fetched.length, 0, "a stock page requests no news");
  await t.go("#news"); ok(t.classes.has("news-mode"), "the news page is a full page of its own"); eq(t.fetched.map((f) => f[0]), ["out/news.json", "out/news_editions.json"], "it requests only the two same-origin files out/news.json and out/news_editions.json");
  eq(t.fetched.map((f) => f[1]), [{ cache: "no-store" }, { cache: "no-store" }], "without a cached copy"); re(t.html(), /No corporate announcements have been published yet\./, "today (no file): the empty state");
  eq(t.headNodes.length, 1, "one style element"); re(t.headNodes[0].textContent, /\.news-mode \.w>\*:not\(#newsView\)\{display:none!important\}/, "which hides the rest of the page only on the news page");
  eq(sections(t.html()), ["all"], "All News first"); await t.go("#news=order-wins"); eq(t.fetched.length, 2, "changing the filter makes no new request"); eq(sections(t.html()), ["order-wins"], "and shows the chosen section");
  await t.go("#compare-pick"); ok(!t.classes.has("news-mode"), "leaving the news route leaves the news page"); await t.go(""); ok(!t.classes.has("news-mode"), "and the dashboard comes back");
  for (const [k, f, st] of [["a 404", undefined, 404], ["a network error", "reject", 200], ["not a publication", { items: [rec()] }, 200], ["a string", "x", 200]]) {
    t = boot("#news", { file: f, status: st }); await sleep(20); re(t.html(), /data-news-state="none"/, k + ": the empty state, no error"); eq(cards(t.html()), [], k + ": no cards"); }
  const pub = env([rec({ published_at: "2026-12-12T10:00:00+05:30" }), rec({ symbol: "INFY", company: "Infosys Ltd", categories: ["Fundraising"], published_at: "2026-12-11T10:00:00+05:30" }), rec({ url: "http://bad.example/x" })]);
  const realNow = Date.now; Date.now = () => NOW.getTime(); const RealDate = Date;
  global.Date = class extends RealDate { constructor(...a) { if (a.length) super(...a); else super(NOW.getTime()); } static now() { return NOW.getTime(); } };
  t = boot("#news", { file: pub }); await sleep(20);
  eq(cards(t.html()).length, 2, "a published file: the valid announcements are shown, the invalid one is dropped");
  const v = t.view(); v.search.value = "infy"; v.l.input({ target: v.search }); eq(cards(v.body.innerHTML).length, 1, "the company search filters the cards in place");
  v.search.value = ""; v.l.input({ target: v.search }); eq(cards(v.body.innerHTML).length, 2, "clearing it shows all again");
  v.l.input({ target: null }); v.l.input({ target: { getAttribute: () => null } }); v.l.click({ target: null }); ok(true, "stray events are ignored");
  v.l.click({ target: { closest: (q) => (q === "[data-news-back]" ? {} : null) } }); eq(window.location.hash, "", "Back returns to the dashboard");
  global.Date = RealDate; Date.now = realNow;

  // ================= 8. what the module does not do =================
  eq((code.match(/fetch\(/g) || []).length, 1, "one fetch call"); re(code, /fetch\(f,\{cache:"no-store"\}\)/, "uncached"); re(code, /Promise\.all\(\[get\(FILE\),get\(EFILE\)\]\)/, "of FILE and EFILE only");
  eq((code.match(/get\(/g) || []).length, 2, "get() is called exactly for those two files");
  no(code, /https?:\/\/(?!\/)/, "no outside address in the code"); no(code, /news_state|approved_news|news_trust|api\.github|githubusercontent|NEWS_PUBLIC_DISPLAY_APPROVED/, "no anchor, no news repository, no trust file, no gate switch");
  no(code, /localStorage|sessionStorage|indexedDB|XMLHttpRequest|eval\(|Function\(|document\.write|innerHTML\s*\+=|insertAdjacentHTML|<script/, "no storage, no eval, no raw HTML insertion");
  no(html.replace(TAG + code + "</script>", ""), /news\.json/, "nothing else in the page reads the news file");
  // the repository's safety state is unchanged
  ok(!fs.existsSync(ROOT + "/news_trust.json"), "no news_trust.json in the repository");
  const updateWorkflow = fs.readFileSync(ROOT + "/.github/workflows/update.yml", "utf8");
re(updateWorkflow, /NEWS_PUBLIC_DISPLAY_APPROVED: "false"/, "corporate news display gate remains closed");
re(updateWorkflow, /if: hashFiles\('news_feed_trust\.json'\) != ''[\s\S]*?NEWS_PUBLIC_DISPLAY_APPROVED: "true"[\s\S]*?run: bash news_feed\/ci\/feed_step\.sh _site/, "update workflow enables only trusted signed editions");

const marketWorkflow = fs.readFileSync(ROOT + "/.github/workflows/market_data.yml", "utf8");
re(marketWorkflow, /NEWS_PUBLIC_DISPLAY_APPROVED: "false"/, "corporate news carry-forward gate remains closed");
re(marketWorkflow, /if: hashFiles\('news_feed_trust\.json'\) != ''[\s\S]*?NEWS_PUBLIC_DISPLAY_APPROVED: "true"[\s\S]*?run: bash news_feed\/ci\/feed_step\.sh _site/, "market workflow enables only trusted signed editions");
  ok(!fs.existsSync(ROOT + "/out/news.json"), "no news file in the repository");
  console.log("News dashboard tests passed (" + checks + " checks)");
})().catch((e) => { console.error(e); process.exit(1); });
