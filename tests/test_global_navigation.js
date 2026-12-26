// Run: node tests/test_global_navigation.js   (no network, no browser; stubs the DOM, location and fetch)
// Tests Phase 5I: the global stock search and the persistent section navigation. Navigation only: the one existing Company Search is mounted in a
// global bar, section links reuse the existing sections of Stock Detail, and the address keeps the stock and the section (#stock=SYM&section=KEY).
const fs = require("fs"), cp = require("child_process"), assert = require("assert");
const { legacy } = require("./legacy_5i.js");
const ROOT = __dirname + "/..";
const html = fs.readFileSync(ROOT + "/index.html", "utf8").replace(/\r\n/g, "\n");
let checks = 0;
const eq = (a, b, m) => { checks++; assert.deepStrictEqual(a, b, m); }, ok = (c, m) => { checks++; assert.ok(c, m); }, re = (s, r, m) => { checks++; assert.match(s, r, m); }, no = (s, r, m) => { checks++; assert.doesNotMatch(s, r, m); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const modOf = (h, tag) => (h.split(tag)[1] || "").split("</script>")[0];
const NAVTAG = '<script type="module" id="stocklens-nav">', SRCHTAG = '<script type="module" id="stocklens-search">';
const navCode = modOf(html, NAVTAG), srchCode = modOf(html, SRCHTAG);
const blocks = html.split("<script>").slice(1).map((x) => x.split("</script>")[0]);
const detailCode = blocks.find((b) => b.includes("Stock Detail view")) || "";
const css = html.split("<style>")[1].split("</style>")[0];
ok(navCode.length > 2000 && srchCode.length > 2000 && detailCode.length > 2000, "the navigation, search and Stock Detail code are found");

// ---------- 1. the 5I layer is the ONLY change to the Phase 5H.6 page ----------
let base = ""; try { base = cp.execSync("git show aa4ace1:index.html", { cwd: ROOT, encoding: "utf8", maxBuffer: 1 << 26 }).replace(/\r\n/g, "\n"); } catch (e) { base = ""; }
// The search module was changed on purpose after 5I (universe search, test_company_search.js pins it). It is compared on its own below; EVERYTHING ELSE is still compared byte for byte.
const SRCHMOD = /<script type="module" id="stocklens-search">[\s\S]*?<\/script>\n/;
if (base) {
  eq((legacy(html).match(new RegExp(SRCHMOD.source, "g")) || []).length, 1, "exactly one search module in the page minus the 5I layer"); eq((base.match(new RegExp(SRCHMOD.source, "g")) || []).length, 1, "and exactly one in the Phase 5H.6 page");
  eq(legacy(html).replace(SRCHMOD, "") === base.replace(SRCHMOD, ""), true, "the page minus the Phase 5I layer and minus the search module is byte-for-byte the Phase 5H.6 page minus its search module: nothing else changed");
  eq(legacy(html).indexOf('<script type="module" id="stocklens-search">') === base.indexOf('<script type="module" id="stocklens-search">'), true, "the search module still sits at exactly the same place in the page");
}
eq((html.match(/<script/g) || []).length, 19, "nineteen script elements: thirteen before, plus the navigation module (5I), the market module (5J), the per-stock-file layer (Stage 1 coverage), the opt-in local live layer (Phase 3), the read-only Quarterly Results module and the Corporate News dashboard module");

// ---------- 2. the global bar: one search, persistent, outside the views that are hidden by detail/compare mode ----------
const bodyAt = html.indexOf("<body>"), wAt = html.indexOf('<div class="w">'), barAt = html.indexOf('<div id="globalBar">');
ok(barAt > bodyAt && barAt < wAt, "the global bar sits right after <body>, outside .w (so .detail-mode and .compare-mode, which hide .w's children, never hide it)");
re(html, /<div class="gb-search" id="globalSearchHost"><\/div>/, "the bar has the host for the global search");
{ const barHtml = html.slice(barAt, wAt), at = (t) => barHtml.indexOf(t);
  ok(at('id="gbBrand"') > -1 && at('id="gbBrand"') < at('id="gbSections"') && at('id="gbSections"') < at('id="globalSearchHost"'), "order of the bar: brand, then the section links, then the search at the far end (reading and tab order match the picture)");
  re(css, /#globalBar \.gb-search\{[^}]*margin-left:auto/, "the search is pushed to the extreme right of the bar");
  re(css, /#globalBar \.gb-sections ul\{[^}]*justify-content:flex-start/, "the section links sit together, next to the brand"); }
eq((html.match(/id="companySearch"/g) || []).length, 1, "the search input is written in exactly one place (the existing module): no second implementation");
eq((html.match(/SLSearch\s*=/g) || []).length, 1, "one search module");
no(navCode, /fundamentals\.json|company_profiles\.json|fetch\(|XMLHttpRequest|localStorage/, "the navigation reads no data, fetches nothing and stores nothing: it reuses the search module's own data");
no(navCode, /createElement\("input"\)|type="search"|placeholder=/, "the navigation module builds no search box of its own");
re(srchCode, /\$\("globalSearchHost"\)/, "the existing search module mounts itself in the global bar when it exists");
re(srchCode, /document\.querySelector\("header"\)/, "and still mounts under the header when there is no bar (unchanged fallback)");

// ---------- 2b. ONE primary header: the old "StockLens India" row is gone, nothing it linked to was deleted ----------
{ const body = html.slice(bodyAt, html.indexOf("<script"));
  no(body, /<nav aria-label="Main">/, "the old primary navigation row is not rendered");
  no(body, /<b>StockLens India<\/b>/, "the old 'StockLens India' brand is not rendered as a header");
  for (const l of ["Demo", "All scans", "More data", "News &amp; filings", "Stock page", "More tools", "Roadmap", "Costs", "Earning", "Pros &amp; cons", "SEBI rules"]) no(body, new RegExp('<a href="#[a-z]+">' + l + "</a>"), "no duplicate header link: " + l);
  eq((body.match(/<nav\b/g) || []).length, 1, "exactly one <nav> in the page's markup (the global bar's)");
  eq((html.match(/class="gb-brand"/g) || []).length, 1, "exactly one StockLens brand in a header");
  eq((html.match(/id="globalBar"/g) || []).length, 1, "exactly one global bar");
  for (const id of ["demo", "all", "more", "news", "stock", "tools", "road", "cost", "money", "pc", "law"]) no(html, new RegExp('<(section|h2|div)[^>]* id="' + id + '"'), "the old homepage section #" + id + " is gone (Phase 5J replaced the descriptive homepage by the market dashboard)");
  re(html, /<h1 class="mk-h1">Market Today<\/h1>/, "the page's own heading is the dashboard's, content, not a second header");
  eq(html.indexOf("</style></head><body>\n<div id=\"globalBar\">") > -1, true, "the global bar is the first thing in the page");
}

// ---------- 3. the navigation module: routes and the registry of destinations ----------
function loadNav(hash = "", extra = {}) {
  const calls = { scroll: [] }, attrs = {}, listeners = {};
  global.MutationObserver = undefined;
  const mkEl = (id) => { const e = { id, innerHTML: "", textContent: "", attrs: {}, hidden: false, listeners: {}, setAttribute(k, v) { e.attrs[k] = String(v); }, removeAttribute(k) { delete e.attrs[k]; }, getAttribute(k) { return k in e.attrs ? e.attrs[k] : null; }, hasAttribute(k) { return k in e.attrs; }, addEventListener(t, f) { (e.listeners[t] = e.listeners[t] || []).push(f); }, removeEventListener(t, f) { e.listeners[t] = (e.listeners[t] || []).filter((x) => x !== f); }, focus() { e.focused = true; }, contains() { return false; }, querySelector() { return null; }, getBoundingClientRect: () => ({ top: 0, height: 50 }),
    querySelectorAll() { const cur = (e.anchors = e.anchors && e.anchorsFor === e.innerHTML ? e.anchors : [...e.innerHTML.matchAll(/<a [^>]*data-gb-(section|compare|news)="([^"]*)"[^>]*>/g)].map((m) => { const a = { attrs: { ["data-gb-" + m[1]]: m[2] }, getAttribute(k) { return k in a.attrs ? a.attrs[k] : null; }, setAttribute(k, v) { a.attrs[k] = String(v); }, removeAttribute(k) { delete a.attrs[k]; } }; return a; })); e.anchorsFor = e.innerHTML; return cur; } }; return e; };
  const els = { globalBar: mkEl("globalBar"), gbSections: mkEl("gbSections"), gbToggle: mkEl("gbToggle"), detail: mkEl("detail") };
  els.gbSections.attrs.hidden = ""; els.gbToggle.attrs.hidden = "";
  let h = hash;
  global.window = { location: { get hash() { return h; }, set hash(v) { h = String(v); } }, addEventListener: (t, f) => { listeners[t] = f; }, scrollTo: (x, y) => calls.scroll.push(y), pageYOffset: 0 };
  global.document = { getElementById: (i) => els[i] || null, addEventListener() {}, body: { classList: { add() {}, remove() {}, contains: () => false } } };
  Object.assign(els.detail, extra.detail || {}); Object.assign(els, extra.els || {});
  window.pageYOffset = 0; document.querySelectorAll = (q) => (q === "h3" ? extra.h3s || [] : []); document.querySelector = () => null;
  (0, eval)(navCode);
  return { N: window.SLNav, els, calls, listeners, setHash: (v) => { h = v; } };
}
const T = loadNav();
const N = T.N;
eq(N.SECTIONS.map((s) => s.key), ["overview", "fundamentals", "financials", "shareholding", "technical", "research"], "the destinations are exactly the sections that exist today, in menu order");
eq(N.SECTIONS.map((s) => s.label), ["Overview", "Fundamentals", "Financials", "Shareholding", "Technical", "Research"], "with readable labels");
ok(N.SECTIONS.every((s) => typeof s.find === "function"), "each destination finds an existing element of Stock Detail (no copied content)");
eq(N.SECTIONS.filter(N.onBar).map((s) => s.key), ["overview", "fundamentals", "financials", "technical", "research"], "the bar shows every destination except Shareholding, which stays a Stock Detail section (route and page link)");
eq(N.sectionOf("shareholding").bar, false, "Shareholding is kept in the registry (its route and scrolling still work) but marked off the bar");
eq([N.NEWS_HASH, N.NEWS_LABEL], ["#news", "Corporate News & Announcements"], "the Corporate News & Announcements item opens the #news dashboard");
re(navCode, /#detailShareholding/, "Shareholding goes to the existing Shareholding Pattern section"); re(navCode, /#detailResearch/, "Research to the existing Stock Research section"); re(navCode, /#detailTech/, "Technical to the existing technical area");
re(navCode, /"Financial Health"/, "Financials to the existing Financial Health area"); re(navCode, /heading\(b,"Overview"\)/, "Fundamentals to the existing Fundamental Screen heading");
no(navCode.replace(/\/\*[\s\S]*?\*\//g, ""), /Quarterly|Results/i, "no Quarterly Results destination in the navigation code (comments aside)");
no(JSON.stringify(N.SECTIONS.map((s) => s.label + s.key)), /result|quarter/i, "no fake Quarterly Results link in the registry");
no(html.split(NAVTAG)[0].split('<div id="globalBar">')[1].split('<div class="w">')[0], /result|quarter/i, "nor in the bar's markup");
eq(N.hashFor("TCS", "shareholding"), "#stock=TCS&section=shareholding", "the address for TCS + Shareholding");
eq(N.hashFor("TCS", "financials"), "#stock=TCS&section=financials", "and TCS + Financials");
eq(N.hashFor("TCS"), "#stock=TCS", "a stock alone keeps the existing address");
eq(N.hashFor("M&M", "research"), "#stock=M%26M&section=research", "a symbol with & is encoded, so the section separator stays unambiguous");
eq(N.hashFor("TCS", "nonsense"), "#stock=TCS", "an unknown section is never written into an address");
eq(N.compareHash("TCS"), "#compare-pick=TCS", "Compare is the existing comparison route");
eq(N.parse("#stock=TCS&section=shareholding"), { symbol: "TCS", section: "shareholding", rawSection: "shareholding" }, "a direct link parses to stock and section");
eq(N.parse("#stock=TCS"), { symbol: "TCS", section: null, rawSection: null }, "the existing stock route still parses");
eq(N.parse("#stock=m%26m&section=technical"), { symbol: "M&M", section: "technical", rawSection: "technical" }, "the symbol is decoded and upper-cased, as the existing modules do");
for (const k of N.SECTIONS.map((s) => s.key)) eq(N.parse(N.hashFor("INFY", k)), { symbol: "INFY", section: k, rawSection: k }, "round trip " + k);
eq(N.parse("#stock=TCS&section=bogus"), { symbol: "TCS", section: null, rawSection: "bogus" }, "an unknown section fails safely: the stock still opens, the section is ignored");
for (const bad of ["", "#", "#stock=", "#stock=&section=research", "#stock=%E0%A4%A&section=research", "#stock=!!!", "#stock=TCS&section=", "#stock=TCS&section=a b", "#stock=TCS&section=research&x=1", "#stock=TCS&other=1", "#section=research", "#compare-pick=TCS", "#stock=TCS&section=" + "x".repeat(31), "#stock=" + "A".repeat(21), "#stock=123"]) eq(N.parse(bad), null, "unparseable or not a stock route: " + JSON.stringify(bad));
eq(N.parse(null), null, "no address at all");
{ // the existing routing in every module accepts the new form and rejects what it always rejected
  const routes = html.match(/var m=\/\^#stock=\(\[\^&\]\+\)\(\?:&section=\[A-Za-z0-9_-\]\{1,30\}\)\?\$\/\.exec\(window\.location\.hash\|\|""\);if\(!m\)return null;/g) || [];
  eq(routes.length, 9, "all nine route readers accept an optional &section=");
  const R = /^#stock=([^&]+)(?:&section=[A-Za-z0-9_-]{1,30})?$/;
  for (const [h, want] of [["#stock=TCS", "TCS"], ["#stock=TCS&section=shareholding", "TCS"], ["#stock=TCS&section=zzz", "TCS"], ["#stock=TCS&x=1", null], ["#stock=TCS&section=a/b", null], ["#compare-pick=TCS", null], ["", null]]) { const m = R.exec(h); eq(m ? m[1] : null, want, "reader: " + JSON.stringify(h)); }
  no(html, /\^#stock=\(\[\^&\]\+\)\$\//, "no reader still has the old strict pattern (they would drop the stock on a section link)");
}

// ---------- 4. the bar behaves: sections for the open stock, preserved symbol and section, active section, safe unknowns ----------
{ const t = loadNav("#stock=TCS&section=shareholding"); const nav = t.els.gbSections, bar = t.els.globalBar;
  ok(!nav.hasAttribute("hidden") && bar.hasAttribute("data-stock"), "on a stock the section navigation is shown");
  const links = [...nav.innerHTML.matchAll(/<a href="([^"]*)" data-gb-(?:section|compare|news)="([^"]*)">([^<]*)<\/a>/g)].map((m) => ({ href: m[1].replace(/&amp;/g, "&"), key: m[2], label: m[3].replace(/&amp;/g, "&") }));
  eq(links.map((l) => l.label), ["Overview", "Fundamentals", "Financials", "Technical", "Research", "Corporate News & Announcements"], "the top navigation: the stock's sections without Shareholding, then Corporate News & Announcements (Books follows)");
  ok(links.slice(0, 5).every((l) => l.href === "#stock=TCS&section=" + l.key), "every section link keeps the stock symbol and carries its section");
  eq(links[5].href, "#news", "Corporate News & Announcements opens the news dashboard");
  no(nav.innerHTML, /data-gb-compare|>Compare<|>Shareholding</, "neither Compare nor Shareholding is on the bar");
  eq(nav.innerHTML.match(/aria-current="true"/g), null, "the links are plain; the active one is marked by the bar");
  eq(t.els.gbToggle.textContent, "Shareholding ▾", "the compact menu button names the current section (the active section is shown)");
  t.setHash("#stock=INFY&section=research"); t.listeners.hashchange();
  ok(/#stock=INFY&section=research/.test(nav.innerHTML.replace(/&amp;/g, "&")), "changing the stock rebuilds the links for the new stock"); eq(t.els.gbToggle.textContent, "Research ▾", "and the active section follows the address");
  t.setHash("#stock=INFY&section=bogus"); t.listeners.hashchange(); eq(t.els.gbToggle.textContent, "Sections ▾", "an unknown section: no section is marked, nothing breaks"); ok(!bar.hasAttribute("data-open"), "and the menu is closed");
  t.setHash(""); t.listeners.hashchange(); ok(!nav.hasAttribute("hidden") && !bar.hasAttribute("data-stock"), "on the dashboard the bar is still there (it is the one header of every view)");
  eq([...nav.innerHTML.replace(/&amp;/g, "&").matchAll(/<a href="([^"]*)" data-gb-(?:section|compare|news)="([^"]*)"/g)].map((m) => m[2] + "=" + m[1]), ["overview=#home=overview", "fundamentals=#home=fundamentals", "financials=#home=financials", "technical=#home=technical", "research=#", "1=#news"], "the dashboard shows the SAME links as a stock page, each to its dashboard equivalent (Research needs a stock, so it is not a route)");
  no(nav.innerHTML, /data-gb-compare|>Compare<|>Shareholding</, "and neither Compare nor Shareholding is on the dashboard bar");
  no(nav.innerHTML, /#stock=|&(amp;)?section=/, "and not one stockless stock address: nothing broken to open");
  eq([...nav.innerHTML.matchAll(/data-gb-pick="([a-z]+)"/g)].map((m) => m[1]), ["research"], "only Research (no market-dashboard section of its own) asks for a stock first; Shareholding is no longer on the bar");
  { const act = () => nav.querySelectorAll().filter((x) => x.getAttribute("aria-current") === "true").map((x) => x.getAttribute("data-gb-section") || "news"); t.setHash("#stock=TCS&section=technical"); t.listeners.hashchange(); eq(act(), ["technical"], "exactly the current section carries aria-current"); t.setHash(""); t.listeners.hashchange(); eq(act(), ["overview"], "on the plain dashboard Overview is the current item"); t.setHash("#home=technical"); t.listeners.hashchange(); eq(act(), ["technical"], "a dashboard destination is marked current"); t.setHash("#demo"); t.listeners.hashchange(); eq(act(), [], "an old in-page anchor marks nothing and breaks nothing");
    t.setHash("#compare=TCS,INFY"); t.listeners.hashchange(); eq(act(), [], "on the comparison view no bar item is current (Compare is not on the bar)"); t.setHash("#compare-pick"); t.listeners.hashchange(); eq(act(), [], "nor on the comparison picker");
    t.setHash("#news"); t.listeners.hashchange(); eq(act(), ["news"], "on the news dashboard Corporate News & Announcements is the current item"); t.setHash("#news=order-wins"); t.listeners.hashchange(); eq(act(), ["news"], "also on a filtered news view"); eq(t.els.gbToggle.textContent, "Corporate News ▾", "and the compact menu button names it"); }
  t.setHash("#compare=TCS,INFY"); t.listeners.hashchange(); ok(nav.hasAttribute("hidden") === false, "on the comparison view the bar stays"); eq(t.els.gbToggle.textContent, "Compare ▾", "and the compact menu button says Compare");
  t.setHash("#compare-pick"); t.listeners.hashchange(); eq(t.els.gbToggle.textContent, "Compare ▾", "also on the comparison picker");
  t.setHash("#stock=TCS"); t.listeners.hashchange(); ok(/data-gb-section="research"/.test(nav.innerHTML), "and a stock brings its section links back");
  t.setHash("#stock=zzz-nothing&section=shareholding"); t.listeners.hashchange(); ok(/#stock=ZZZ-NOTHING&section=research/.test(nav.innerHTML.replace(/&amp;/g, "&")), "an unknown stock still routes (the Stock Detail view shows its own 'not found'), even with the Shareholding section in the address; the bar does not crash");
}
{ // jumping to a section scrolls to the existing element, below the bar; a stock with the section absent is safe
  const el = (top) => ({ getBoundingClientRect: () => ({ top, height: 10 }), parentNode: null });
  const sh = el(1200); const detail = { querySelector: (q) => (q === "#detailShareholding" ? sh : null), querySelectorAll: () => [] };
  const t = loadNav("#stock=TCS&section=shareholding", { detail });
  eq(t.calls.scroll, [1200 - 50 - 8], "a direct link scrolls to the Shareholding section, below the 50px bar with 8px of air");
  const t2 = loadNav("#stock=TCS&section=technical", { detail }); eq(t2.calls.scroll, [], "a section that is not on the page (yet, or at all) scrolls nowhere and does not throw");
  const t3 = loadNav("#stock=TCS", { detail }); eq(t3.calls.scroll, [], "no section: no scroll");
}
{ // Back/Forward from a section to the bare stock returns to the top
  const detail = { querySelector: (q) => (q === "#detailShareholding" ? { getBoundingClientRect: () => ({ top: 900 }) } : null), querySelectorAll: () => [] };
  const t = loadNav("#stock=TCS&section=shareholding", { detail }); t.calls.scroll.length = 0; t.setHash("#stock=TCS"); t.listeners.hashchange(); eq(t.calls.scroll, [0], "going Back to the stock itself returns to its top");
}

{ // Shareholding is not on the bar, so a Stock Detail page that has the section gets its own link to it, keeping the stock
  const made = [], kids = [];
  const sh = { getBoundingClientRect: () => ({ top: 900 }) };
  const detail = { firstElementChild: { nextSibling: null }, firstChild: null, querySelector: (q) => (q === "#detailShareholding" ? sh : q === "#detailShLink" ? kids.find((k) => k.id === "detailShLink") || null : null), querySelectorAll: () => [], insertBefore: (n) => { kids.push(n); n.parentNode = detail; } };
  const t = loadNav("#stock=TCS", { detail });
  document.createElement = (tag) => { const e = { tag, style: {}, innerHTML: "", querySelector: () => ({ getAttribute: () => (e.innerHTML.match(/href="([^"]*)"/) || [])[1].replace(/&amp;/g, "&") }) }; made.push(e); return e; };
  t.N.shLink();
  eq(kids.length, 1, "one Shareholding link is added to the Stock Detail page");
  re(kids[0].innerHTML.replace(/&amp;/g, "&"), /href="#stock=TCS&section=shareholding"/, "it opens this stock's Shareholding section (the existing route)");
  t.N.shLink(); eq(kids.length, 1, "and it is added only once");
  const t2 = loadNav("#stock=TCS", { detail: { querySelector: () => null, querySelectorAll: () => [], insertBefore: () => { throw new Error("must not insert"); } } });
  t2.N.shLink(); ok(true, "a stock without a Shareholding section gets no link (nothing inserted)");
  delete document.createElement;
}

// ---------- 4b. the dashboard: the same bar, each destination an existing dashboard section; Shareholding asks for a stock ----------
eq(N.HOME.map((h) => h.key), ["overview", "fundamentals", "financials", "technical"], "dashboard destinations: Overview, Fundamentals, Financials, Technical; Shareholding and Research belong to a stock");
ok(N.HOME.every((h) => N.sectionOf(h.key)), "each is one of the bar's own items (same labels as on a stock page)");
eq([N.parseHome("#home=fundamentals"), N.parseHome("#home=technical"), N.parseHome("#home=financials"), N.parseHome("#home=overview")], ["fundamentals", "technical", "financials", "overview"], "dashboard routes parse");
for (const bad of ["", "#", "#home=", "#home=shareholding", "#home=research", "#home=nonsense", "#home=technical&x=1", "#home=Technical", "#stock=TCS", "#compare-pick", "#technical", null]) eq(N.parseHome(bad), null, "not a dashboard route (shareholding has none: no stockless route): " + JSON.stringify(bad));
eq(N.homeHash("technical"), "#home=technical", "the address of a dashboard destination");
{ // the destinations are real elements of the page as shipped (Phase 5J dashboard)
  re(html, /<h2 id="screener">Fundamental screen<\/h2>/, "Fundamentals goes to the existing Fundamental screen (#screener)"); re(html, /<section class="mk-sec" id="mk-swing">/, "Technical to the dashboard's Swing Market Watch");
  re(html, /id="ftabs"/, "Financials to the existing Financial Health / Cash Flow tabs of the Fundamental screen");
  eq((html.match(/id="ftabs"/g) || []).length + (html.match(/id="screener"/g) || []).length + (html.match(/id="mk-swing"/g) || []).length, 3, "and each exists once");
  re(navCode, /\$\("screener"\)/, "Fundamentals finds #screener"); re(navCode, /\$\("ftabs"\)/, "Financials finds #ftabs"); re(navCode, /\$\("mk-swing"\)/, "Technical finds #mk-swing"); no(navCode, /\$\("news"\)|h3\(/, "no reference to the removed News section or the h3 search"); }
{ const top = (t) => ({ getBoundingClientRect: () => ({ top: t }) });
  const t = loadNav("#home=technical", { els: { "mk-swing": top(700) } }); eq(t.calls.scroll, [700 - 50 - 8], "a direct dashboard link scrolls to Swing Market Watch, just below the bar");
  const t2 = loadNav("#home=fundamentals", { els: { screener: top(900) } }); eq(t2.calls.scroll, [900 - 50 - 8], "Fundamentals to the Fundamental screen");
  const t3 = loadNav("#home=financials", { els: { ftabs: top(1500) } }); eq(t3.calls.scroll, [1500 - 50 - 8], "Financials to the Financial Health / Cash Flow tabs");
  const t5 = loadNav("#home=technical"); eq(t5.calls.scroll, [], "a destination that is not on the page scrolls nowhere and does not throw");
  const t6 = loadNav("#home=nonsense", { els: { "mk-swing": top(700) } }); eq(t6.calls.scroll, [], "an unknown dashboard destination fails safely");
  const t4 = loadNav("#home=research", { els: { news: top(2400) } }); eq(t4.calls.scroll, [], "Research has no dashboard destination any more (a stock first)");
  const t7 = loadNav("", { els: { "mk-swing": top(700) } }); eq(t7.calls.scroll, [], "the plain dashboard does not scroll"); }
{ // Shareholding from the dashboard: choose a stock first, with the one existing search
  const mkIn = () => { const e = { attrs: { placeholder: "Search company or symbol..." }, listeners: {}, focused: false, getAttribute(k) { return k in e.attrs ? e.attrs[k] : null; }, setAttribute(k, v) { e.attrs[k] = String(v); }, addEventListener(t, f) { (e.listeners[t] = e.listeners[t] || []).push(f); }, removeEventListener(t, f) { e.listeners[t] = (e.listeners[t] || []).filter((x) => x !== f); }, focus() { e.focused = true; } }; return e; };
  const input = mkIn(); const t = loadNav("", { els: { companySearch: input } });
  const click = t.els.gbSections.listeners.click[0]; let pd = false;
  click({ target: { closest: (q) => (/data-gb-pick/.test(q) ? { getAttribute: () => "shareholding" } : null) }, preventDefault() { pd = true; } });
  ok(pd, "the click does not follow a link"); ok(input.focused, "the existing search is focused"); re(input.attrs.placeholder, /Pick a stock to see its Shareholding/, "with a hint");
  eq(t.els.globalBar.hasAttribute("data-open"), false, "the menu is closed");
  input.listeners.blur[0](); eq(input.attrs.placeholder, "Search company or symbol...", "and the placeholder is restored on blur");
  click({ target: { closest: (q) => (/data-gb-pick/.test(q) ? { getAttribute: () => "research" } : null) }, preventDefault() {} }); re(input.attrs.placeholder, /Pick a stock to see its Research/, "Research asks for a stock the same way"); input.listeners.blur[0]();
  let pd2 = false; click({ target: { closest: () => null }, preventDefault() { pd2 = true; } }); ok(!pd2, "other clicks in the bar are left alone"); }

// ---------- 5. the existing search, reused: finds TCS, opens TCS, mounts in the global bar ----------
const FUND = { as_of: "2026-10-01", source: "Upstox", stocks: [
  { symbol: "TCS", company_name: "TATA CONSULTANCY SERV LT", sector: "IT - Software" }, { symbol: "RELIANCE", company_name: "RELIANCE INDUSTRIES LTD", sector: "Oil" }, { symbol: "HDFCBANK", company_name: "HDFC BANK LTD", sector: "Bank" }, { symbol: "M&M", company_name: "MAHINDRA & MAHINDRA LTD", sector: "Auto" }] };
async function loadSearch({ bar = true } = {}) {
  const fetched = [], docL = {}, reg = {}; let hash = "";
  const mk = (id) => { const e = { id, value: "", innerHTML: "", textContent: "", attrs: {}, listeners: {}, parentNode: null, children: [], setAttribute(k, v) { e.attrs[k] = String(v); }, getAttribute(k) { return k in e.attrs ? e.attrs[k] : null; }, removeAttribute(k) { delete e.attrs[k]; }, hasAttribute(k) { return k in e.attrs; }, addEventListener(t, f) { (e.listeners[t] = e.listeners[t] || []).push(f); }, contains() { return false; }, appendChild(c) { c.parentNode = e; e.children.push(c); if (c.id === "stockSearch") { reg.stockSearch = c; for (const id of ["companySearch", "companySearchList", "companySearchMsg"]) reg[id] = mk(id); } } }; return e; };
  const host = mk("globalSearchHost"); if (bar) reg.globalSearchHost = host;
  const w = { children: [], insertBefore(el) { el.parentNode = w; w.children.push(el); if (el.id === "stockSearch") { reg.stockSearch = el; for (const id of ["companySearch", "companySearchList", "companySearchMsg"]) reg[id] = mk(id); } } };
  const header = { tagName: "HEADER", parentNode: w };
  global.MutationObserver = undefined;
  global.window = { location: { get hash() { return hash; }, set hash(v) { hash = String(v); } }, addEventListener() {}, scrollTo() {} };
  global.document = { body: { classList: { add() {}, remove() {}, contains: () => false } }, head: { appendChild: (e) => { if (e.id) reg[e.id] = e; } }, getElementById: (i) => reg[i] || null, addEventListener: (t, f) => { (docL[t] = docL[t] || []).push(f); }, querySelector: (q) => (q === "header" ? header : null), createElement: () => mk("") };
  global.fetch = async (u) => { fetched.push(u); const f = { "fundamentals.json": FUND, "company_profiles.json": { stocks: [] } }[u.split("/").pop()]; return { ok: !!f, json: async () => JSON.parse(JSON.stringify(f)) }; };
  (0, eval)(srchCode);
  const P = { host, w, reg, fetched, S: window.SLSearch, hash: () => hash.replace(/^#/, ""),
    type: async (t) => { reg.companySearch.value = t; (reg.companySearch.listeners.input || []).forEach((f) => f({})); await sleep(25); },
    click: (sym) => (reg.companySearchList.listeners.click || []).forEach((f) => f({ target: { closest: (s) => (s === "[data-symbol]" ? { getAttribute: () => sym } : null) } })),
    key: (k) => (reg.companySearch.listeners.keydown || []).forEach((f) => f({ key: k, preventDefault() {} })),
    options: () => [...(reg.companySearchList.innerHTML.matchAll(/data-symbol="([^"]*)"/g))].map((m) => m[1]) };
  return P;
}
(async () => {
  { const P = await loadSearch();
    ok(P.host.children.some((c) => c.id === "stockSearch"), "the existing Company Search is mounted INSIDE the global bar");
    ok(!P.w.children.some((c) => c.id === "stockSearch"), "and nowhere else (no second copy under the header)");
    re(P.reg.stockSearch.innerHTML, /aria-label="Search stocks"/, "in the bar the input is labelled for screen readers"); no(P.reg.stockSearch.innerHTML, /<label/, "(no visible label taking room in the bar)");
    await P.type("TCS"); eq(P.options()[0], "TCS", "the global search finds TCS");
    P.click("TCS"); eq(P.hash(), "stock=TCS", "selecting TCS opens TCS (the existing Stock Detail route)");
    await P.type("reliance"); eq(P.options()[0], "RELIANCE", "company names work through the global search");
    await P.type("hdfc"); P.key("ArrowDown"); P.key("Enter"); eq(P.hash(), "stock=HDFCBANK", "Enter opens the top result, as before");
    await P.type("m&m"); P.click("M&M"); eq(P.hash(), "stock=M%26M", "a symbol with & opens correctly");
    await P.type("zzzzzz"); eq(P.options(), [], "an unknown stock lists nothing (fails safely)"); eq(P.hash(), "stock=M%26M", "and does not change the route");
    for (const f of P.fetched) re(f, /^out\/(fundamentals|company_profiles|stock_directory)\.json$/, "only the identity files are read (the two existing ones, and the optional stock directory): " + f);
  }
  { const P = await loadSearch({ bar: false }); ok(P.w.children.some((c) => c.id === "stockSearch"), "without a global bar the search still mounts under the header (unchanged fallback)"); }

  // ---------- 6. the markup and CSS: mobile navigation without overflow ----------
  re(html, /<button type="button" class="gb-toggle" id="gbToggle" aria-expanded="false" aria-controls="gbSections" hidden>/, "the mobile menu button exists, is a real button, and is wired to the section list");
  re(html, /<nav class="gb-sections" id="gbSections" aria-label="Stock sections" hidden><\/nav>/, "the section navigation is a labelled <nav>");
  re(css, /#globalBar\{[^}]*position:sticky;top:0/, "the bar stays on screen while scrolling (persistent)");
  re(css, /@container \(max-width:1149px\)\{#globalBar \.gb-toggle\{display:inline-flex/, "the compact navigation is a container query on the bar itself (below the width the full link row needs)");
  re(css, /#globalBar\[data-open\] \.gb-sections\{display:block\}/, "the menu opens on demand");
  re(css, /@container \(max-width:1149px\)\{[^}]*\}#globalBar \.gb-search\{flex:1 1 12rem;max-width:none;order:1\}/, "compact layout (tablet): the search fills the row between the brand and the menu button");
  re(css, /@container \(max-width:599px\)\{#globalBar \.gb-toggle\{margin-left:auto\}#globalBar \.gb-search\{flex:1 1 100%;max-width:none;order:3\}\}/, "compact layout (phone): the search gets its own full-width row, on the dashboard too (it stays easy to reach)");
  re(css, /#globalBar \.gb-search\{flex:1 0 15\.5rem;min-width:0;max-width:23\.75rem;margin-left:auto\}/, "desktop: the search never shrinks below 15.5rem, so its placeholder is not cut off (the menu collapses first)");
  re(css, /#globalBar #stockSearch input\{[^}]*min-height:40px\}/, "desktop: the search input is a comfortable target");
  re(css, /@container \(max-width:1149px\)\{[^\n]*#globalBar #stockSearch input\{min-height:44px\}/, "compact: the search input is a 44px touch target");
  re(css, /#globalBar \.gb-toggle\{display:none;align-items:center;min-height:44px;/, "the menu button is a 44px touch target");
  re(css, /#globalBar \.gb-sections a\{min-height:44px/, "touch targets are at least 44px on small screens");
  ok(css.indexOf("@container (max-width:1149px)") > 0 && css.indexOf("@container (max-width:599px)") > css.indexOf("@container (max-width:1149px)"), "both compact steps are present, in order");
  const bar = css.slice(css.indexOf("#globalBar{"), css.indexOf("}}", css.indexOf("@container (max-width:599px)")) + 2);
  no(bar, /overflow-x\s*:\s*(auto|scroll)|white-space\s*:\s*nowrap|(?<![-\w])width\s*:\s*\d+(px|rem)|min-width\s*:\s*\d+(px|rem)|transition|animation|@keyframes/, "no fixed widths, no nowrap, no scroll-strip hack, no animation in the bar");
  no(bar, /@media/, "no new media rules (the existing tests pin those); the bar adapts to its own width");
  re(bar, /gb-sections ul\{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap/, "desktop: the links wrap instead of overflowing");
  re(bar, /grid-template-columns:repeat\(auto-fit,minmax\(min\(130px,100%\),1fr\)\)/, "mobile: a grid whose columns can never be wider than the screen");
  re(bar, /overflow-wrap:anywhere/, "long labels wrap");
  eq(css.match(/@media[^{]+/g), null, "the main style block has no media rule: its only ones were the system dark-mode rules, removed on purpose so the light theme is the default (approved)");
  eq(html.match(/@media[^{]+/g), ["@media(max-width:640px)"], "and the page's one other media rule is unchanged");
  console.log("Global navigation tests passed (" + checks + " checks)");
})().catch((e) => { console.error("GLOBAL NAVIGATION TEST FAILED:", e && e.message ? e.message : e); if (e && e.stack) console.error(e.stack.split("\n").slice(0, 4).join("\n")); process.exit(1); });
