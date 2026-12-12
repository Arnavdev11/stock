/*
 * StockLens News Admin (offline page) - core logic. No DOM, no network: the same file runs in the browser and in Node.js tests.
 *
 *   text        limits, HTML/control-character checks, the 8-consecutive-word copy check
 *   categories  the 14 categories and the keyword rules that suggest them
 *   rights      Blocked / Review / Clear
 *   directory   NSE symbol verification against stock_directory.json (schema 1)
 *   dates       publication date/time parsing (day-first, IST)
 *   feeds       saved NSE/BSE feed files (RSS/Atom XML, saved HTML pages) -> drafts; untrusted input, parsed as text only
 *   items       draft -> pending item; approve / reject / restore / edit; publishing preview (public fields only)
 *   vault       encrypted vault file (PBKDF2-SHA256 600,000 -> AES-256-GCM), WebCrypto only
 *   publication signed snapshot for publishing: canonical JSON, envelope checks, signature check, diff, duplicates
 *   signing     ECDSA P-256 signing key kept wrapped inside the vault; signs exports
 *
 * The rules are a port of the Python news_admin package (phase 1); the tests check both against the same cases.
 */
(function (root) {
  "use strict";
  var NA = {};
  NA.VERSION = "1.1.0";
  NA.SCHEMA_VERSION = 1;

  // ------------------------------------------------------------------------------------------------ text
  var T = NA.text = {
    MAX_SOURCE_TEXT: 1000, MAX_HEADLINE: 160, MAX_SUMMARY: 280, MAX_SUMMARY_LINES: 2, MIN_SUMMARY: 20,
    MAX_SOURCE_NAME: 80, MAX_URL: 500, MAX_NOTE: 500, MAX_COMPANY: 120, COPY_RUN: 8
  };
  var HTML_RE = /<\s*\/?\s*[A-Za-z!?]|&(#\d+|#x[0-9A-Fa-f]+|[A-Za-z][A-Za-z0-9]{1,30});/;
  var CTRL_RE = /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/;
  var WORD_RE = /[\p{L}\p{N}]+(?:['’][\p{L}\p{N}]+)?/gu;

  T.clean = function (v) {
    if (v === null || v === undefined) return "";
    var s = String(v).normalize("NFC").replace(/\r\n?/g, "\n").replace(/ /g, " ").replace(/​/g, "").replace(/\t/g, " ");
    return s.split("\n").map(function (l) { return l.replace(/ {2,}/g, " ").trim(); }).join("\n").trim();
  };
  T.oneLine = function (v) { return T.clean(v).replace(/\s+/g, " ").trim(); };
  T.hasHtml = function (s) { return HTML_RE.test(s || ""); };
  T.hasCtrl = function (s) { return CTRL_RE.test(s || ""); };
  T.words = function (s) {
    var m = String(s || "").normalize("NFKC").match(WORD_RE) || [];
    return m.map(function (w) { return w.replace(/’/g, "'").toLowerCase(); });
  };
  T.normaliseHeadline = function (s) { return T.words(s).join(" "); };
  T.copiedRuns = function (own, source, run) {
    run = run || T.COPY_RUN;
    var a = T.words(own), b = T.words(source);
    if (a.length < run || b.length < run) return [];
    var grams = new Set();
    for (var i = 0; i + run <= b.length; i++) grams.add(b.slice(i, i + run).join("\u0001"));
    var hits = [], k = 0;
    while (k <= a.length - run) {
      if (grams.has(a.slice(k, k + run).join("\u0001"))) {
        var j = k + run;
        while (j < a.length && grams.has(a.slice(j - run + 1, j + 1).join("\u0001"))) j++;
        hits.push(a.slice(k, j).join(" "));
        k = j;
      } else k++;
    }
    return hits;
  };
  T.summaryProblems = function (s) {
    if (!s) return ["summary_missing: add your own reviewed summary (at most 2 lines)"];
    var p = [];
    if (s.length > T.MAX_SUMMARY) p.push("summary_too_long: " + s.length + " characters, the limit is " + T.MAX_SUMMARY);
    var lines = s.split("\n");
    if (lines.length > T.MAX_SUMMARY_LINES) p.push("summary_too_many_lines: " + lines.length + " lines, the limit is " + T.MAX_SUMMARY_LINES);
    if (lines.some(function (l) { return !l.trim(); })) p.push("summary_blank_line: remove the empty line");
    if (s.length < T.MIN_SUMMARY) p.push("summary_too_short: at least " + T.MIN_SUMMARY + " characters");
    if (T.hasHtml(s)) p.push("summary_has_html: plain text only");
    if (T.hasCtrl(s)) p.push("summary_has_control_characters");
    if (/https?:\/\/|www\./i.test(s)) p.push("summary_has_link: put the link in the source link field only");
    return p;
  };
  T.headlineProblems = function (h) {
    if (!h) return ["headline_missing"];
    var p = [];
    if (h.length > T.MAX_HEADLINE) p.push("headline_too_long: " + h.length + " characters, the limit is " + T.MAX_HEADLINE);
    if (h.indexOf("\n") >= 0) p.push("headline_has_line_break");
    if (T.hasHtml(h)) p.push("headline_has_html: plain text only");
    if (T.hasCtrl(h)) p.push("headline_has_control_characters");
    return p;
  };

  // ------------------------------------------------------------------------------------------------ categories
  var C = NA.categories = {};
  C.CATEGORIES = ["Financial Results", "Orders and Contracts", "Acquisitions and Mergers", "Fundraising", "Dividends and Corporate Actions",
    "Insider and Promoter Transactions", "Credit Ratings", "Management Changes", "Capex and Expansion", "Legal and Regulatory",
    "Bulk and Block Deals", "Government and Policy", "Economy and Markets", "Other Material Announcements"];
  C.FALLBACK = { corporate_announcements: "Other Material Announcements", business_market_headlines: "Economy and Markets" };
  C.HEADLINE_ONLY = ["Government and Policy", "Economy and Markets"];
  var ALIASES = {
    "results": "Financial Results", "financial results": "Financial Results", "earnings": "Financial Results",
    "orders": "Orders and Contracts", "order": "Orders and Contracts", "contracts": "Orders and Contracts", "order win": "Orders and Contracts",
    "acquisition": "Acquisitions and Mergers", "acquisitions": "Acquisitions and Mergers", "merger": "Acquisitions and Mergers", "m&a": "Acquisitions and Mergers",
    "fundraise": "Fundraising", "fund raising": "Fundraising", "fundraising": "Fundraising",
    "dividend": "Dividends and Corporate Actions", "dividends": "Dividends and Corporate Actions", "corporate actions": "Dividends and Corporate Actions",
    "corporate action": "Dividends and Corporate Actions",
    "insider": "Insider and Promoter Transactions", "promoter": "Insider and Promoter Transactions", "insider trading": "Insider and Promoter Transactions",
    "rating": "Credit Ratings", "ratings": "Credit Ratings", "credit rating": "Credit Ratings",
    "management": "Management Changes", "management change": "Management Changes", "kmp": "Management Changes",
    "capex": "Capex and Expansion", "expansion": "Capex and Expansion",
    "legal": "Legal and Regulatory", "regulatory": "Legal and Regulatory", "regulation": "Legal and Regulatory",
    "deals": "Bulk and Block Deals", "bulk deal": "Bulk and Block Deals", "block deal": "Bulk and Block Deals",
    "policy": "Government and Policy", "government": "Government and Policy",
    "economy": "Economy and Markets", "markets": "Economy and Markets", "market": "Economy and Markets", "macro": "Economy and Markets",
    "other": "Other Material Announcements"
  };
  C.RULES = [
    ["Financial Results", "results_words", /\b(financial results?|quarterly results?|q[1-4]\s?(fy)?\d{0,4} results?|audited results?|unaudited results?|net profit|earnings)\b/i],
    ["Orders and Contracts", "order_words", /\b(order (win|received|inflow|book)|receipt of (an? )?orders?|(receives?|received|bags?|bagged|wins?|won|secures?|secured) (an? |the )?([\w-]+ ){0,3}(orders?|contracts?)|award of order|letter of (award|intent)|contracts? (worth|won|awarded)|work orders?|purchase orders?|bagging)\b/i],
    ["Acquisitions and Mergers", "acquisition_words", /\b(acquisitions?|acquires?|acquired|to acquire|takeover|amalgamation|merger|merge|demerger|scheme of arrangement|stake purchase|regulation 29|sast)\b/i],
    ["Fundraising", "fundraise_words", /\b(fund ?rais(e|ing)|qip|qualified institutions? placement|preferential (issue|allotment)|rights issue|ncds?|non-convertible debentures?|commercial paper|ipo|offer for sale|allotment of (equity|warrants|securities))\b/i],
    ["Dividends and Corporate Actions", "corporate_action_words", /\b(dividend|bonus issue|bonus shares|stock split|sub-?division|buy-?back|record date|book closure|face value)\b/i],
    ["Insider and Promoter Transactions", "insider_words", /\b(insider trading|promoters? (buy|sell|sold|bought|pledge|stake)|pledge|encumbrance|regulation 7|regulation 31|creation of pledge|release of pledge)\b/i],
    ["Credit Ratings", "rating_words", /\b(credit ratings?|rating (upgrade|downgrade|reaffirmed|assigned|action)|crisil|icra|care ratings|india ratings|brickwork|acuite|outlook (revised|stable|positive|negative))\b/i],
    ["Management Changes", "management_words", /\b(change in (directors?|kmp|management)|appoint(s|ed|ment)? (of )?(an? )?(new )?(ceo|cfo|md|managing director|chairman|director|company secretary|whole-?time director|kmp)|resign(s|ed|ation)|cessation|re-?appointment)\b/i],
    ["Capex and Expansion", "capex_words", /\b(capex|capital expenditure|new (plant|facility|factory|unit)|capacity (expansion|addition)|commission(s|ed|ing) (of )?(a |the )?(plant|unit|facility|capacity)|greenfield|brownfield|expansion)\b/i],
    ["Legal and Regulatory", "legal_words", /\b(sebi order|show cause|penalty|litigation|court|tribunal|nclt|nclat|arbitration|settlement order|adjudication|regulatory action|tax demand|gst demand|income tax (demand|search))\b/i],
    ["Bulk and Block Deals", "deal_words", /\b(bulk deals?|block deals?)\b/i],
    ["Government and Policy", "policy_words", /\b(ministry|cabinet|government of india|govt\.?|union budget|(trade|industrial|fiscal|tax|government) policy|pib|gazette notification|rbi (policy|circular|guidelines)|sebi (circular|consultation|board meeting)|gst council)\b/i],
    ["Economy and Markets", "economy_words", /\b(gdp|inflation|cpi|wpi|repo rate|monetary policy|iip|fii|fpi|dii|sensex|nifty|rupee|bond yields?|crude oil|trade deficit|current account|forex reserves)\b/i]
  ];
  var ROUTINE_RE = /\b(trading window|closure of trading window|newspaper (advertisement|publication)|analysts?\/?institutional investor meet|investor meet|copy of newspaper|loss of share certificates?|duplicate share certificates?)\b/i;
  C.canonical = function (name) {
    var s = String(name || "").trim().replace(/\s+/g, " ");
    for (var i = 0; i < C.CATEGORIES.length; i++) if (s.toLowerCase() === C.CATEGORIES[i].toLowerCase()) return C.CATEGORIES[i];
    return ALIASES[s.toLowerCase()] || null;
  };
  C.parseList = function (value) {
    var out = [], unknown = [];
    var parts = Array.isArray(value) ? value : String(value || "").split(/[;,|\n]/);
    parts.forEach(function (part) {
      part = String(part).trim();
      if (!part) return;
      var c = C.canonical(part);
      if (c === null) unknown.push(part); else if (out.indexOf(c) < 0) out.push(c);
    });
    return { categories: out, unknown: unknown };
  };
  C.suggest = function (stream) {
    var blob = Array.prototype.slice.call(arguments, 1).filter(Boolean).join(" \n ");
    var fired = {};
    C.RULES.forEach(function (r) {
      if (stream === "corporate_announcements" && C.HEADLINE_ONLY.indexOf(r[0]) >= 0) return;
      if (!fired[r[0]] && r[2].test(blob)) fired[r[0]] = r[1];
    });
    var out = C.CATEGORIES.filter(function (c) { return fired[c]; }).map(function (c) { return { category: c, rule: fired[c] }; });
    return out.length ? out : [{ category: C.FALLBACK[stream], rule: "fallback" }];
  };
  C.isRoutine = function () { return Array.prototype.some.call(arguments, function (t) { return ROUTINE_RE.test(t || ""); }); };

  // ------------------------------------------------------------------------------------------------ rights
  var R = NA.rights = { BLOCKED: "blocked", REVIEW: "review", CLEAR: "clear" };
  R.EXCHANGE_HOSTS = ["nseindia.com", "nseindia.in", "nsearchives.nseindia.com", "archives.nseindia.com", "nsearchives.nseindia.in", "bseindia.com"];
  R.PIB_HOSTS = ["pib.gov.in", "pib.nic.in"];
  R.SEBI_HOSTS = ["sebi.gov.in"];
  R.SHORTENER_HOSTS = ["bit.ly", "t.co", "tinyurl.com", "goo.gl", "ow.ly", "buff.ly", "lnkd.in", "rb.gy", "cutt.ly", "is.gd", "shorturl.at"];
  R.REDIRECT_HOSTS = ["google.com", "news.google.com", "l.facebook.com", "lm.facebook.com", "out.reddit.com"];
  R.MEDIA_HOSTS = ["economictimes.indiatimes.com", "indiatimes.com", "livemint.com", "business-standard.com", "moneycontrol.com",
    "thehindubusinessline.com", "financialexpress.com", "reuters.com", "bloomberg.com", "ndtvprofit.com", "cnbctv18.com", "zeebiz.com",
    "thehindu.com", "hindustantimes.com", "businesstoday.in", "fortuneindia.com", "outlookbusiness.com", "indianexpress.com"];
  R.TERMS = {
    nse: "NSE terms of use, Clause 8: no display, publication or hyperlinking of NSE content without NSE's prior written permission. Clause 9: no systematic or automated collection.",
    bse: "BSE disseminates announcements 'as is'; its disclaimer bars reproduction without prior written permission.",
    sebi: "SEBI website policy: linking is free (open in a new window, never framed); reproducing text needs permission by email and attribution.",
    pib: "PIB: material may be reproduced free of charge without prior approval, with attribution; third-party material inside a release is excluded.",
    media: "Publisher's terms apply. Show only your own headline wording and summary with a link; never the article text or images.",
    government: "Government or regulator source whose reuse terms are not recorded here: check the site's copyright or reuse policy.",
    company: "Company press release on the company's own site: link and attribute; do not copy the release text.",
    unknown: "Unknown source: check who published it and their reuse terms before approving."
  };
  function hostOf(url) { try { return new URL(url).hostname.toLowerCase().replace(/\.$/, ""); } catch (e) { return ""; } }
  function hostIn(h, list) { return list.some(function (d) { return h === d || h.slice(-(d.length + 1)) === "." + d; }); }
  R.hostOf = hostOf;
  R.linkProblems = function (url) {
    if (!url) return ["link_missing: every item needs the original https link"];
    var u;
    try { u = new URL(url); } catch (e) { return ["link_not_valid: " + String(url).slice(0, 80)]; }
    var p = [];
    if (u.protocol !== "https:") p.push("link_not_https: the original link must start with https://");
    var h = u.hostname.toLowerCase();
    if (!h || h.indexOf(".") < 0) p.push("link_has_no_host");
    if (u.username || u.password) p.push("link_has_credentials");
    if (/\s/.test(url)) p.push("link_has_spaces");
    if (hostIn(h, R.SHORTENER_HOSTS) || (hostIn(h, R.REDIRECT_HOSTS) && (u.pathname.indexOf("/url") === 0 || u.search.indexOf("url=") >= 0)))
      p.push("link_not_original: use the original page, not a shortened or redirect link");
    return p;
  };
  R.family = function (sourceType, url, sourceName) {
    var h = hostOf(url), n = String(sourceName || "").trim().toLowerCase();
    if (hostIn(h, ["bseindia.com"]) || ["bse", "bse ltd", "bse limited"].indexOf(n) >= 0) return "bse";
    if (hostIn(h, R.EXCHANGE_HOSTS) || ["nse", "national stock exchange", "nse india"].indexOf(n) >= 0) return "nse";
    if (hostIn(h, R.SEBI_HOSTS) || n === "sebi") return "sebi";
    if (hostIn(h, R.PIB_HOSTS) || n === "pib" || n === "press information bureau") return "pib";
    if (sourceType === "media" || hostIn(h, R.MEDIA_HOSTS)) return "media";
    if (sourceType === "government_regulator") return "government";
    if (sourceType === "company_release") return "company";
    return "unknown";
  };
  R.assess = function (sourceType, url, sourceName, copyProblems, downgrade) {
    var reasons = [];
    if (!String(sourceName || "").trim()) reasons.push("attribution_missing: add the source name");
    reasons = reasons.concat(R.linkProblems(url)).concat(copyProblems || []);
    var fam = R.family(sourceType, url, sourceName), note = R.TERMS[fam];
    if (reasons.length) return { status: R.BLOCKED, family: fam, reasons: reasons, terms_note: note };
    var h = hostOf(url), clear = false;
    if (fam === "pib" && hostIn(h, R.PIB_HOSTS)) clear = true;
    else if (fam === "company" && sourceType === "company_release" && !(hostIn(h, R.EXCHANGE_HOSTS) || hostIn(h, R.MEDIA_HOSTS) ||
      hostIn(h, R.SHORTENER_HOSTS) || hostIn(h, R.PIB_HOSTS) || hostIn(h, R.SEBI_HOSTS))) clear = true;
    if (clear && !downgrade) return { status: R.CLEAR, family: fam, reasons: [], terms_note: note };
    return { status: R.REVIEW, family: fam, reasons: [clear && downgrade ? "downgraded_by_owner" : "rights_unclear_for_" + fam], terms_note: note };
  };

  // ------------------------------------------------------------------------------------------------ directory
  var D = NA.directory = { MAX_CANDIDATES: 3 };
  var ISIN_RE = /^IN[A-Z0-9]{9}[0-9]$/, SYMBOL_RE = /^[A-Z0-9][A-Z0-9&\-]{0,19}$/;
  D.SYMBOL_RE = SYMBOL_RE;
  var MARKET_WIDE = ["MARKET-WIDE", "MARKET WIDE", "MARKETWIDE", "MARKET", "-", "NA", "N/A", "NONE"];
  var NAME_NOISE = ["LTD", "LIMITED", "LT", "CO", "COMPANY", "CORP", "CORPN", "CORPORATION", "INC", "PVT", "PRIVATE", "THE", "AND", "OF", "INDIA", "IND"];
  var ABBREV = { SERV: "SERVICES", SERVICE: "SERVICES", INDS: "INDUSTRIES", INDUS: "INDUSTRIES", TECH: "TECHNOLOGIES", TECHNOLOGY: "TECHNOLOGIES",
    MGMT: "MANAGEMENT", FIN: "FINANCE", FINANCIAL: "FINANCE", INTL: "INTERNATIONAL", ENGG: "ENGINEERING", PHARMA: "PHARMACEUTICALS", CHEM: "CHEMICALS" };
  function nameTokens(name) {
    return String(name || "").toUpperCase().replace(/&/g, " & ").replace(/[^A-Z0-9& ]/g, " ").split(/\s+/).filter(Boolean)
      .map(function (t) { return ABBREV[t] || t; }).filter(function (t) { return NAME_NOISE.indexOf(t) < 0 && t !== "&"; });
  }
  D.marketWideWord = function (v) { return MARKET_WIDE.indexOf(String(v || "").trim().toUpperCase()) >= 0; };
  D.fromDoc = function (doc) {
    if (!doc || doc.schema_version !== 1 || doc.kind !== "stock_directory" || !Array.isArray(doc.symbols)) throw new Error("not a stock_directory document (schema_version 1)");
    if (doc.symbols.length === 0 || doc.symbols.length > 20000) throw new Error("the stock directory is empty or too large");
    var bySym = {}, byIsin = {}, tokens = {};
    doc.symbols.forEach(function (e) {
      if (!e || typeof e !== "object" || Object.keys(e).sort().join(",") !== "isin,name,symbol") throw new Error("each directory entry must hold exactly symbol, isin and name");
      if (typeof e.symbol !== "string" || !SYMBOL_RE.test(e.symbol) || typeof e.isin !== "string" || !ISIN_RE.test(e.isin) || typeof e.name !== "string" || !e.name.trim())
        throw new Error("unusable directory entry: " + JSON.stringify(e).slice(0, 80));
      if (bySym[e.symbol]) throw new Error("duplicate symbol in the directory: " + e.symbol);
      var entry = { symbol: e.symbol, isin: e.isin, name: e.name };
      bySym[e.symbol] = entry;
      if (!byIsin[e.isin]) byIsin[e.isin] = entry;
      tokens[e.symbol] = nameTokens(e.name);
    });
    return { kind: "directory", builtOn: doc.built_on || null, size: doc.symbols.length, bySymbol: bySym, byIsin: byIsin, tokens: tokens };
  };
  D.missing = function () { return { kind: "missing", size: 0, builtOn: null }; };
  D.candidates = function (dir, name, limit) {
    limit = limit || D.MAX_CANDIDATES;
    if (!dir || dir.kind !== "directory") return [];
    var want = nameTokens(name);
    if (!want.length) return [];
    var scored = [];
    Object.keys(dir.tokens).forEach(function (sym) {
      var toks = dir.tokens[sym];
      if (!toks.length) return;
      var score = 0;
      want.forEach(function (w) {
        if (toks.indexOf(w) >= 0) score += 1;
        else if (w.length >= 4 && toks.some(function (t) { return t.indexOf(w) === 0 || (t.length >= 4 && w.indexOf(t) === 0); })) score += 0.6;
      });
      if (score <= 0) return;
      var share = score / want.length, cover = score / toks.length;
      if (share < 0.5) return;
      scored.push([-(share + cover), sym]);
    });
    scored.sort(function (a, b) { return a[0] - b[0] || (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0); });
    return scored.slice(0, limit).map(function (s) { var e = dir.bySymbol[s[1]]; return { symbol: e.symbol, isin: e.isin, name: e.name }; });
  };
  D.resolve = function (dir, symbol, isin, name, marketWideAllowed) {
    var sym = String(symbol || "").trim().toUpperCase(), isinV = String(isin || "").trim().toUpperCase();
    var res = { status: "missing", company: null, candidates: [], problems: [] };
    if (D.marketWideWord(sym) || (!sym && !isinV && D.marketWideWord(name))) {
      if (marketWideAllowed) { res.status = "market_wide"; return res; }
      res.problems.push("symbol_required: corporate announcements need a verified NSE symbol; market-wide is only for headlines");
      return res;
    }
    if (!dir || dir.kind !== "directory") {
      if (marketWideAllowed && !sym && !isinV) { res.status = "market_wide"; return res; }
      res.status = (sym || isinV) ? "not_found" : "missing";
      res.problems.push("directory_not_loaded: load stock_directory.json in Settings to verify NSE symbols");
      return res;
    }
    var bySym = sym ? dir.bySymbol[sym] : null, byIsin = isinV ? dir.byIsin[isinV] : null;
    if (isinV && !ISIN_RE.test(isinV)) res.problems.push("isin_not_valid: " + isinV);
    if (sym && !bySym) res.problems.push("symbol_not_in_directory: " + sym + " is not in the NSE stock directory");
    if (isinV && ISIN_RE.test(isinV) && !byIsin) res.problems.push("isin_not_in_directory: " + isinV);
    if (bySym && byIsin && bySym.symbol !== byIsin.symbol) {
      res.status = "conflict";
      res.problems.push("symbol_isin_conflict: " + sym + " is " + bySym.name + ", but ISIN " + isinV + " is " + byIsin.symbol);
      return res;
    }
    var hit = bySym || byIsin;
    if (hit && !res.problems.length) { res.status = "verified"; res.company = { symbol: hit.symbol, isin: hit.isin, name: hit.name }; return res; }
    if (hit && !bySym && sym) res.candidates = [{ symbol: hit.symbol, isin: hit.isin, name: hit.name }];
    if (!res.candidates.length && name) res.candidates = D.candidates(dir, name);
    if (res.candidates.length) res.status = "candidates";
    else if (sym || isinV) res.status = "not_found";
    else if (marketWideAllowed) res.status = "market_wide";
    else res.problems.push("symbol_required: corporate announcements need a verified NSE symbol");
    return res;
  };

  // ------------------------------------------------------------------------------------------------ dates (IST)
  var DT = NA.dates = {};
  var MONTHS = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, sept: 9, oct: 10, nov: 11, dec: 12,
    january: 1, february: 2, march: 3, april: 4, june: 6, july: 7, august: 8, september: 9, october: 10, november: 11, december: 12 };
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function validYmd(y, m, d) {
    if (!(y >= 2000 && y <= 2100 && m >= 1 && m <= 12 && d >= 1)) return false;
    var dim = new Date(Date.UTC(y, m, 0)).getUTCDate();
    return d <= dim;
  }
  function parseTime(s) {
    s = String(s || "").trim().replace(/\b(IST|hrs\.?|hours)\b/ig, "").trim();
    if (!s) return null;
    var m = s.match(/^(\d{1,2})[:.](\d{2})(?::(\d{2}))?\s*([AaPp][Mm])?$/) || s.match(/^(\d{1,2})\s*([AaPp][Mm])$/);
    if (!m) return undefined;
    var h, mi, se, ap;
    if (m.length === 3) { h = +m[1]; mi = 0; se = 0; ap = m[2]; } else { h = +m[1]; mi = +m[2]; se = m[3] ? +m[3] : 0; ap = m[4]; }
    if (ap) { if (h < 1 || h > 12) return undefined; ap = ap.toLowerCase(); if (ap === "pm" && h !== 12) h += 12; if (ap === "am" && h === 12) h = 0; }
    if (h > 23 || mi > 59 || se > 59) return undefined;
    return [h, mi, se];
  }
  function toIst(y, mo, d, h, mi, se, offsetMinutes) {
    // a wall-clock time at UTC+offset -> the same instant in IST
    var ms = Date.UTC(y, mo - 1, d, h, mi, se) - offsetMinutes * 60000 + 330 * 60000;
    var t = new Date(ms);
    return [t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate(), t.getUTCHours(), t.getUTCMinutes(), t.getUTCSeconds()];
  }
  /* -> {published_at, time_known, problem}. Day-first (03/04/2026 is 3 April). An explicit UTC offset is converted to IST. */
  DT.parseWhen = function (dateValue, timeValue) {
    var s = T.oneLine(dateValue).replace(/\b(IST|hrs\.?)\b/ig, "").trim();
    if (!s) return { published_at: null, time_known: false, problem: "date_missing: add the publication date" };
    var y, mo, d, tm = null, off = null, m;
    var rest = "";
    if ((m = s.match(/^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?\s*(Z|[+-]\d{2}:?\d{2})?)?$/))) {
      y = +m[1]; mo = +m[2]; d = +m[3]; rest = m[4] || "";
      if (m[5]) off = m[5] === "Z" ? 0 : (m[5][0] === "-" ? -1 : 1) * (+m[5].replace(/[^0-9]/g, "").slice(0, 2) * 60 + +m[5].replace(/[^0-9]/g, "").slice(2));
    } else if ((m = s.match(/^(?:[A-Za-z]{3},?\s+)?(\d{1,2})[\s\-\/.]([A-Za-z]{3,9})[\s\-\/.,]+(\d{4})(?:\s+(.*?))?$/))) {
      d = +m[1]; mo = MONTHS[m[2].toLowerCase()]; y = +m[3]; rest = m[4] || "";
    } else if ((m = s.match(/^([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})(?:\s+(.*?))?$/))) {
      mo = MONTHS[m[1].toLowerCase()]; d = +m[2]; y = +m[3]; rest = m[4] || "";
    } else if ((m = s.match(/^(\d{1,2})[\-\/.](\d{1,2})[\-\/.](\d{4})(?:\s+(.*?))?$/))) {
      d = +m[1]; mo = +m[2]; y = +m[3]; rest = m[4] || "";
    } else if ((m = s.match(/^(\d{4})\/(\d{2})\/(\d{2})(?:\s+(.*?))?$/))) {
      y = +m[1]; mo = +m[2]; d = +m[3]; rest = m[4] || "";
    } else {
      return { published_at: null, time_known: false, problem: "date_not_readable: '" + s.slice(0, 40) + "' (use DD-MM-YYYY, DD-Mon-YYYY or YYYY-MM-DD)" };
    }
    if (!mo || !validYmd(y, mo, d)) {
      if (y && (y < 2000 || y > 2100)) return { published_at: null, time_known: false, problem: "date_out_of_range: " + y };
      return { published_at: null, time_known: false, problem: "date_not_readable: '" + s.slice(0, 40) + "'" };
    }
    rest = rest.trim();
    if (rest) {
      var tz = rest.match(/\s*(GMT|UTC|Z|[+-]\d{2}:?\d{2})$/i);
      if (tz) {
        var z = tz[1].toUpperCase();
        off = (z === "GMT" || z === "UTC" || z === "Z") ? 0 : (z[0] === "-" ? -1 : 1) * (+z.replace(/[^0-9]/g, "").slice(0, 2) * 60 + +z.replace(/[^0-9]/g, "").slice(2));
        rest = rest.slice(0, tz.index).trim();
      }
      tm = parseTime(rest);
      if (tm === undefined) return { published_at: null, time_known: false, problem: "time_not_readable: '" + rest.slice(0, 20) + "' (use HH:MM, 24-hour, IST)" };
    }
    if (timeValue !== undefined && timeValue !== null && String(timeValue).trim()) {
      var t2 = parseTime(timeValue);
      if (t2 === undefined || t2 === null) return { published_at: null, time_known: false, problem: "time_not_readable: '" + String(timeValue).slice(0, 20) + "' (use HH:MM, 24-hour, IST)" };
      tm = t2;
    }
    if (!tm) return { published_at: y + "-" + pad(mo) + "-" + pad(d), time_known: false, problem: null };
    var v = off === null ? [y, mo, d, tm[0], tm[1], tm[2]] : toIst(y, mo, d, tm[0], tm[1], tm[2], off);
    return { published_at: v[0] + "-" + pad(v[1]) + "-" + pad(v[2]) + "T" + pad(v[3]) + ":" + pad(v[4]) + ":" + pad(v[5]) + "+05:30", time_known: true, problem: null };
  };
  DT.stamp = function (date) {
    var t = new Date((date || new Date()).getTime() + 330 * 60000);
    return t.getUTCFullYear() + "-" + pad(t.getUTCMonth() + 1) + "-" + pad(t.getUTCDate()) + "T" + pad(t.getUTCHours()) + ":" + pad(t.getUTCMinutes()) + ":" + pad(t.getUTCSeconds()) + "+05:30";
  };
  DT.pretty = function (p) {
    if (!p) return "no date";
    var m = p.match(/^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}:\d{2}))?/);
    if (!m) return p;
    var names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    return (+m[3]) + " " + names[+m[2] - 1] + " " + m[1] + (m[4] ? ", " + m[4] + " IST" : "");
  };

  // ------------------------------------------------------------------------------------------------ duplicates
  var DUP = NA.duplicates = { WINDOW_DAYS: 3 };
  DUP.normaliseUrl = function (url) {
    var u;
    try { u = new URL(String(url || "").trim()); } catch (e) { return String(url || "").trim().toLowerCase(); }
    var host = u.hostname.toLowerCase().replace(/^www\./, "");
    var port = u.port && u.port !== "80" && u.port !== "443" ? ":" + u.port : "";
    var path = u.pathname.replace(/\/+$/, "") || "/";
    var q = [];
    u.searchParams.forEach(function (v, k) {
      var kl = k.toLowerCase();
      if (kl.indexOf("utm_") === 0 || ["fbclid", "gclid", "mc_cid", "mc_eid"].indexOf(kl) >= 0) return;
      q.push([k, v]);
    });
    q.sort(function (a, b) { return a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : (a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0); });
    return "https://" + host + port + path + (q.length ? "?" + q.map(function (p) { return encodeURIComponent(p[0]) + "=" + encodeURIComponent(p[1]); }).join("&") : "");
  };
  function dayOf(p) { var m = String(p || "").match(/^(\d{4})-(\d{2})-(\d{2})/); return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) / 86400000 : null; }
  function dupKey(it) { return (it.company && it.company.symbol) || (it.market_wide ? "MARKET-WIDE" : null); }
  DUP.find = function (item, others) {
    var url = item.source_url ? DUP.normaliseUrl(item.source_url) : "", head = T.normaliseHeadline(item.headline || item.source_headline);
    var key = dupKey(item), day = dayOf(item.published_at), out = [];
    others.forEach(function (o) {
      if (o.id === item.id) return;
      var reason = null;
      if (url && o.source_url && url === DUP.normaliseUrl(o.source_url)) reason = "same_link";
      else if (head && key && key === dupKey(o) && head === T.normaliseHeadline(o.headline || o.source_headline)) {
        var od = dayOf(o.published_at);
        if (day !== null && od !== null && Math.abs(day - od) <= DUP.WINDOW_DAYS) reason = "same_symbol_and_headline_within_3_days";
      }
      if (reason) out.push({ id: o.id, reason: reason });
    });
    return out;
  };

  // ------------------------------------------------------------------------------------------------ hashing (WebCrypto)
  var subtle = (root.crypto && root.crypto.subtle) || null;
  NA.hasCrypto = function () { return !!subtle; };
  function utf8(s) { return new TextEncoder().encode(s); }
  function hex(buf) { return Array.prototype.map.call(new Uint8Array(buf), function (b) { return (b < 16 ? "0" : "") + b.toString(16); }).join(""); }
  NA.sha256Hex = async function (data) { return hex(await subtle.digest("SHA-256", typeof data === "string" ? utf8(data) : data)); };

  // ------------------------------------------------------------------------------------------------ items
  var I = NA.items = {};
  I.KINDS = ["exchange_announcement", "company_press_release", "official_press_release", "media_news"];
  I.STREAMS = ["corporate_announcements", "business_market_headlines"];
  I.SOURCE_TYPES = ["exchange_filing", "company_release", "government_regulator", "media"];
  I.KIND_STREAM = { exchange_announcement: "corporate_announcements", company_press_release: "corporate_announcements",
    official_press_release: "business_market_headlines", media_news: "business_market_headlines" };
  I.KIND_SOURCE_TYPE = { exchange_announcement: "exchange_filing", company_press_release: "company_release",
    official_press_release: "government_regulator", media_news: "media" };
  I.STATES = ["pending", "approved", "rejected", "published", "withdrawn"];
  I.PUBLIC_FIELDS = ["schema_version", "id", "stream", "headline", "summary", "categories", "company", "symbol", "source_name",
    "source_type", "url", "published_at", "approved_at"];
  I.PRIVATE_ONLY = ["source_text", "source_headline", "note", "rights", "rights_review", "problems", "warnings", "duplicates", "origin",
    "added_at", "state", "symbol_candidates", "category_suggestions", "rejection_reason", "routine", "published_on"];
  I.ITEM_KEYS = ["schema_version", "id", "kind", "stream", "source_type", "state", "headline", "source_headline", "summary", "categories",
    "category_suggestions", "routine", "company", "market_wide", "symbol_status", "symbol_candidates", "source_name", "source_url",
    "source_text", "published_at", "time_known", "added_at", "note", "rights", "rights_review", "problems", "warnings", "duplicates",
    "origin", "approved_at", "rejection_reason", "published_on"];
  I.DRAFT_KEYS = ["kind", "symbol", "isin", "company", "headline", "source_headline", "summary", "source_name", "source_url", "source_text",
    "categories", "note", "published_at", "origin", "warnings"];
  var ID_RE = /^n_[0-9a-f]{20}$/, PUBLISHED_RE = /^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}\+05:30)?$/, STAMP_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+05:30$/;
  I.ID_RE = ID_RE; I.PUBLISHED_RE = PUBLISHED_RE; I.STAMP_RE = STAMP_RE;

  I.newDraft = function (fields) {
    var d = {};
    I.DRAFT_KEYS.forEach(function (k) { d[k] = ""; });
    d.published_at = null; d.origin = { input: "form", row: 1 }; d.warnings = [];
    Object.keys(fields || {}).forEach(function (k) { if (I.DRAFT_KEYS.indexOf(k) >= 0) d[k] = fields[k]; });
    return d;
  };
  I.itemId = async function (kind, url, publishedAt, headline) {
    var key = [kind, url ? DUP.normaliseUrl(url) : "", String(publishedAt || "").slice(0, 10), T.normaliseHeadline(headline)].join("\u001f");
    return "n_" + (await NA.sha256Hex(key)).slice(0, 20);
  };
  var PROPOSED = /\b(propos(ed|es|al)|in-?principle|subject to (shareholder|regulatory|statutory|requisite)? ?approvals?|plans? to|intends? to|considering|to consider|will consider|board meeting to)\b/i;
  var DONE = /\b(completed|completes|has acquired|acquired|concluded|consummated|closed the (deal|acquisition))\b/i;
  var REVENUE = /\brevenues?\b/i;

  /* draft -> pending item, every check applied. `now` is a Date. */
  I.prepare = async function (draft, dir, existing, now, rightsDowngrade) {
    now = now || new Date();
    var problems = [], warnings = (draft.warnings || []).slice();
    var kind = draft.kind;
    if (I.KINDS.indexOf(kind) < 0) throw new Error("draft kind must be one of " + I.KINDS.join(", "));
    var stream = I.KIND_STREAM[kind], sourceType = I.KIND_SOURCE_TYPE[kind];
    var sourceHeadline = T.oneLine(draft.source_headline), headline = T.oneLine(draft.headline);
    if (!headline && sourceHeadline) {
      if (kind === "media_news") problems.push("headline_own_wording_needed: write your own headline for a media item (the publisher's is kept privately)");
      else { headline = sourceHeadline.slice(0, T.MAX_HEADLINE); warnings.push("headline taken from the published subject; edit it if you want your own wording"); }
    }
    var summary = T.clean(draft.summary), sourceText = T.clean(draft.source_text), sourceName = T.oneLine(draft.source_name);
    var sourceUrl = T.oneLine(draft.source_url), note = T.clean(draft.note);
    if (sourceText.length > T.MAX_SOURCE_TEXT) throw new Error("source text over " + T.MAX_SOURCE_TEXT + " characters must be refused before processing");
    if (headline || !sourceHeadline || kind !== "media_news") problems = problems.concat(T.headlineProblems(headline));
    problems = problems.concat(T.summaryProblems(summary));
    if (sourceName.length > T.MAX_SOURCE_NAME) problems.push("source_name_too_long");
    if (T.hasHtml(sourceName)) problems.push("source_name_has_html");
    if (sourceUrl.length > T.MAX_URL) problems.push("link_too_long");
    if (note.length > T.MAX_NOTE) problems.push("note_too_long: at most " + T.MAX_NOTE + " characters");

    var res = D.resolve(dir, draft.symbol, draft.isin, draft.company, stream === "business_market_headlines");
    var marketWide = res.status === "market_wide";
    if (stream === "corporate_announcements" || res.status === "conflict" || res.status === "not_found") problems = problems.concat(res.problems);
    else warnings = warnings.concat(res.problems);
    if (res.status === "candidates") problems.push("pick_company: choose one of " + res.candidates.map(function (c) { return c.symbol; }).join(", ") +
      (stream === "business_market_headlines" ? " or mark it market-wide" : ""));
    if (stream === "corporate_announcements" && res.status === "missing" && !res.problems.length) problems.push("symbol_required: corporate announcements need a verified NSE symbol");

    var publishedAt = draft.published_at || null, timeKnown = !!(publishedAt && publishedAt.indexOf("T") > 0);
    if (!publishedAt) problems.push("publication_date_missing: add the date (and time, IST) the source published it");
    else {
      var nowIst = DT.stamp(now);
      if (timeKnown ? new Date(publishedAt) > now : publishedAt > nowIst.slice(0, 10)) problems.push("publication_in_future: " + publishedAt + " is after now");
      else if ((dayOf(nowIst) - dayOf(publishedAt)) > 365) warnings.push("old_item: published more than a year ago");
    }
    var suggestions = C.suggest(stream, headline, sourceHeadline, sourceText, summary);
    var given = C.parseList(draft.categories);
    if (given.unknown.length) problems.push("category_not_known: " + given.unknown.join(", ") + " (use the 14 categories)");
    var categories = given.categories.length ? given.categories : suggestions.map(function (s) { return s.category; });
    var routine = C.isRoutine(headline, sourceHeadline, sourceText);
    if (routine) warnings.push("routine_filing: trading-window, newspaper-advert or investor-meet notices are usually skipped");

    var copy = [], corpus = [sourceText, kind === "media_news" ? sourceHeadline : ""].filter(Boolean).join("\n");
    [["summary", summary], ["headline", headline]].forEach(function (f) {
      T.copiedRuns(f[1], corpus).forEach(function (run) { copy.push("copy_check_" + f[0] + ": " + T.COPY_RUN + "+ consecutive words copied from the source: \"" + run.slice(0, 120) + "\""); });
    });
    if (kind === "media_news" && headline && sourceHeadline && T.normaliseHeadline(headline) === T.normaliseHeadline(sourceHeadline))
      copy.push("copy_check_headline: identical to the publisher's headline; reword it");
    var rights = R.assess(sourceType, sourceUrl, sourceName, copy, rightsDowngrade);

    var item = {
      schema_version: NA.SCHEMA_VERSION, id: await I.itemId(kind, sourceUrl, publishedAt, headline || sourceHeadline), kind: kind, stream: stream,
      source_type: sourceType, state: "pending", headline: headline, source_headline: sourceHeadline, summary: summary, categories: categories,
      category_suggestions: suggestions, routine: routine, company: res.company, market_wide: marketWide, symbol_status: res.status,
      symbol_candidates: res.candidates, source_name: sourceName, source_url: sourceUrl, source_text: sourceText, published_at: publishedAt,
      time_known: timeKnown, added_at: DT.stamp(now), note: note, rights: rights, rights_review: null, problems: [], warnings: [], duplicates: [],
      origin: draft.origin || { input: "unknown", row: 0 }, approved_at: null, rejection_reason: null, published_on: null
    };
    if (rights.status === R.BLOCKED) rights.reasons.forEach(function (r) { if (problems.indexOf(r) < 0) problems.push(r); });
    var src = item.source_headline + " " + item.source_text, own = item.headline + " " + item.summary;
    if (PROPOSED.test(src) && DONE.test(own) && !DONE.test(src)) warnings.push("status_word: the source describes this as proposed or subject to approval, but your text says completed");
    if (categories.indexOf("Orders and Contracts") >= 0 && REVENUE.test(own) && !REVENUE.test(src)) warnings.push("order_not_revenue: an order is an order received, not revenue; reword");
    item.duplicates = DUP.find(item, existing || []);
    if (item.duplicates.length) warnings.push("possible_duplicate: " + item.duplicates.map(function (d) { return d.id + " (" + d.reason + ")"; }).join(", "));
    item.problems = Array.from(new Set(problems));
    item.warnings = Array.from(new Set(warnings));
    return item;
  };

  I.canApprove = function (it, reviewTicked) {
    var why = it.problems.slice();
    if (it.rights.status === R.BLOCKED && !why.length) why.push("rights_blocked");
    if (it.rights.status === R.REVIEW && !(reviewTicked || it.rights_review)) why.push("rights_review_needed: tick \"I have reviewed the rights for this item\"");
    return { ok: !why.length, why: why };
  };

  I.checkItem = function (it) {
    if (!it || typeof it !== "object") return ["item must be an object"];
    var keys = Object.keys(it).sort().join(","), want = I.ITEM_KEYS.slice().sort().join(",");
    if (keys !== want) return ["keys differ"];
    var p = [];
    if (it.schema_version !== NA.SCHEMA_VERSION) p.push("schema_version");
    if (!ID_RE.test(it.id)) p.push("id not valid");
    if (I.KINDS.indexOf(it.kind) < 0) p.push("kind not valid");
    else if (it.stream !== I.KIND_STREAM[it.kind] || it.source_type !== I.KIND_SOURCE_TYPE[it.kind]) p.push("stream/source_type do not match the kind");
    if (I.STATES.indexOf(it.state) < 0) p.push("state not valid");
    if (typeof it.market_wide !== "boolean" || typeof it.time_known !== "boolean" || typeof it.routine !== "boolean") p.push("booleans");
    if (it.company !== null && !(it.company && Object.keys(it.company).sort().join(",") === "isin,name,symbol")) p.push("company");
    if (it.market_wide && it.company) p.push("a market-wide item cannot name a company");
    if (!Array.isArray(it.categories) || it.categories.some(function (c) { return C.CATEGORIES.indexOf(c) < 0; })) p.push("categories");
    if (!it.rights || ["blocked", "review", "clear"].indexOf(it.rights.status) < 0) p.push("rights.status");
    ["problems", "warnings", "duplicates", "symbol_candidates", "category_suggestions"].forEach(function (k) { if (!Array.isArray(it[k])) p.push(k + " must be a list"); });
    ["headline", "source_headline", "summary", "source_name", "source_url", "source_text", "note"].forEach(function (k) { if (typeof it[k] !== "string") p.push(k + " must be a string"); });
    if (typeof it.source_text === "string" && it.source_text.length > T.MAX_SOURCE_TEXT) p.push("source_text too long");
    if (it.published_at !== null && !PUBLISHED_RE.test(it.published_at)) p.push("published_at");
    if (!STAMP_RE.test(it.added_at)) p.push("added_at");
    if (it.rights_review !== null && !(it.rights_review && it.rights_review.ticked === true && STAMP_RE.test(it.rights_review.at))) p.push("rights_review");
    if (it.approved_at !== null && !STAMP_RE.test(it.approved_at)) p.push("approved_at");
    if ((it.state === "approved" || it.state === "published") && !it.approved_at) p.push("an approved item needs approved_at");
    if (it.state === "rejected" && !(typeof it.rejection_reason === "string" && it.rejection_reason.trim())) p.push("a rejected item needs a reason");
    return p;
  };

  I.publicRecord = function (it, approvedAt) {
    return { schema_version: NA.SCHEMA_VERSION, id: it.id, stream: it.stream, headline: it.headline, summary: it.summary,
      categories: it.categories.slice(), company: it.company ? it.company.name : null, symbol: it.company ? it.company.symbol : null,
      source_name: it.source_name, source_type: it.source_type, url: it.source_url, published_at: it.published_at, approved_at: approvedAt };
  };
  I.validatePublic = function (rec) {
    if (!rec || typeof rec !== "object") return ["record must be an object"];
    var keys = Object.keys(rec), extra = keys.filter(function (k) { return I.PUBLIC_FIELDS.indexOf(k) < 0; }),
      missing = I.PUBLIC_FIELDS.filter(function (k) { return keys.indexOf(k) < 0; });
    var p = [];
    if (extra.length) p.push("private_or_unknown_fields: " + extra.join(", "));
    if (missing.length) p.push("missing_fields: " + missing.join(", "));
    if (p.length) return p;
    if (rec.schema_version !== NA.SCHEMA_VERSION) p.push("schema_version");
    if (!ID_RE.test(rec.id)) p.push("id not valid");
    if (I.STREAMS.indexOf(rec.stream) < 0) p.push("stream not valid");
    if (I.SOURCE_TYPES.indexOf(rec.source_type) < 0) p.push("source_type not valid");
    ["headline", "summary", "source_name", "url"].forEach(function (k) { if (typeof rec[k] !== "string") p.push(k + " must be a string"); });
    if (p.length) return p;
    p = p.concat(T.headlineProblems(rec.headline)).concat(T.summaryProblems(rec.summary));
    if (!rec.source_name.trim() || rec.source_name.length > T.MAX_SOURCE_NAME || T.hasHtml(rec.source_name)) p.push("source_name missing or not plain text");
    if (rec.url.length > T.MAX_URL) p.push("url too long");
    p = p.concat(R.linkProblems(rec.url));
    var cats = rec.categories;
    if (!Array.isArray(cats) || !cats.length || new Set(cats).size !== cats.length || cats.some(function (c) { return C.CATEGORIES.indexOf(c) < 0; }))
      p.push("categories must be a non-empty list of distinct known categories");
    if ((rec.symbol === null) !== (rec.company === null)) p.push("symbol and company must both be set or both be null");
    if (rec.symbol !== null && !(typeof rec.symbol === "string" && SYMBOL_RE.test(rec.symbol))) p.push("symbol not valid");
    if (rec.company !== null && !(typeof rec.company === "string" && rec.company.trim() && rec.company.length <= T.MAX_COMPANY && !T.hasHtml(rec.company))) p.push("company not valid");
    if (rec.stream === "corporate_announcements" && rec.symbol === null) p.push("corporate announcements need a symbol");
    if (rec.stream === "corporate_announcements" && ["exchange_filing", "company_release"].indexOf(rec.source_type) < 0) p.push("source_type does not belong to corporate announcements");
    if (rec.stream === "business_market_headlines" && ["government_regulator", "media"].indexOf(rec.source_type) < 0) p.push("source_type does not belong to business and market headlines");
    if (!PUBLISHED_RE.test(String(rec.published_at))) p.push("published_at not valid");
    if (!STAMP_RE.test(String(rec.approved_at))) p.push("approved_at not valid");
    return p;
  };
  I.publishProblems = function (it) {
    var p = I.checkItem(it).map(function (x) { return "malformed: " + x; });
    if (p.length) return p;
    if (it.state !== "approved") p.push("not_approved: only approved items are published (state is " + it.state + ")");
    if (it.problems.length) p.push("has_blocking_problems: " + it.problems.slice(0, 3).join("; "));
    if (it.rights.status === R.BLOCKED) p.push("rights_blocked");
    if (it.rights.status === R.REVIEW && !it.rights_review) p.push("rights_review_not_ticked");
    if (it.stream === "corporate_announcements" && it.symbol_status !== "verified") p.push("symbol_not_verified");
    if (it.stream === "business_market_headlines" && ["verified", "market_wide"].indexOf(it.symbol_status) < 0) p.push("company_not_settled");
    if (!it.categories.length) p.push("categories_missing");
    if (!it.published_at) p.push("publication_date_missing");
    if (!p.length) p = I.validatePublic(I.publicRecord(it, it.approved_at)).map(function (x) { return "public_record: " + x; });
    return p;
  };

  // ------------------------------------------------------------------------------------------------ the in-memory state and its moves
  var S = NA.state = {};
  S.empty = function () { return { schema_version: NA.SCHEMA_VERSION, created_at: DT.stamp(), items: [], events: [], directory: null }; };
  function event(st, id, action, detail, now) { st.events.push({ at: DT.stamp(now), item_id: id || null, action: action, detail: detail || "" }); if (st.events.length > 5000) st.events.shift(); }
  S.directoryOf = function (st) { try { return st.directory ? D.fromDoc(st.directory) : D.missing(); } catch (e) { return D.missing(); } };
  S.find = function (st, id) { return st.items.find(function (x) { return x.id === id; }) || null; };
  S.addDrafts = async function (st, drafts, now) {
    var dir = S.directoryOf(st), pool = st.items.slice(), known = new Set(st.items.map(function (x) { return x.id; }));
    var added = [], skipped = [];
    for (var i = 0; i < drafts.length; i++) {
      var it = await I.prepare(drafts[i], dir, pool, now);
      if (known.has(it.id)) { skipped.push(it.id); continue; }
      var bad = I.checkItem(it);
      if (bad.length) throw new Error("refused a malformed item: " + bad.join("; "));
      st.items.push(it); pool.push(it); known.add(it.id); added.push(it);
      event(st, it.id, "added", (it.origin.input || "") + (it.origin.row ? " row " + it.origin.row : ""), now);
    }
    return { added: added, skipped: skipped };
  };
  S.EDITABLE = ["headline", "summary", "categories", "symbol", "company", "source_name", "source_url", "source_headline", "source_text", "date", "time", "note", "market_wide"];
  S.edit = async function (st, id, fields, now) {
    var old = S.find(st, id);
    if (!old) throw new Error("no such item");
    if (old.state === "published") throw new Error("a published item cannot be edited here");
    Object.keys(fields).forEach(function (k) { if (S.EDITABLE.indexOf(k) < 0) throw new Error("not editable: " + k); });
    var comp = old.company || {};
    var draft = I.newDraft({ kind: old.kind, headline: old.headline, source_headline: old.source_headline, summary: old.summary,
      categories: old.categories.join("; "), symbol: comp.symbol || (old.market_wide ? "MARKET-WIDE" : ""), isin: comp.isin || "",
      company: comp.name || "", source_name: old.source_name, source_url: old.source_url, source_text: old.source_text, note: old.note,
      published_at: old.published_at, origin: old.origin });
    if (fields.market_wide === true) { fields = Object.assign({}, fields, { symbol: "MARKET-WIDE", company: "" }); }
    Object.keys(fields).forEach(function (k) {
      if (k === "date" || k === "time" || k === "market_wide") return;
      draft[k] = Array.isArray(fields[k]) ? fields[k].join("; ") : fields[k];
    });
    if ("symbol" in fields) draft.isin = "";
    if ("date" in fields || "time" in fields) {
      var pub = old.published_at || "";
      var w = DT.parseWhen("date" in fields ? fields.date : pub.slice(0, 10), "time" in fields ? fields.time : (pub.indexOf("T") > 0 ? pub.slice(11, 16) : ""));
      draft.published_at = w.published_at;
      if (w.problem) draft.warnings.push(w.problem);
    }
    if (String(draft.source_text || "").length > T.MAX_SOURCE_TEXT) throw new Error("source text over " + T.MAX_SOURCE_TEXT + " characters is refused");
    var others = st.items.filter(function (x) { return x.id !== id; });
    var nu = await I.prepare(draft, S.directoryOf(st), others, now);
    nu.id = old.id; nu.added_at = old.added_at; nu.origin = old.origin;
    nu.state = old.state === "approved" ? "pending" : old.state;
    nu.rejection_reason = nu.state === "rejected" ? old.rejection_reason : null;
    st.items[st.items.indexOf(old)] = nu;
    event(st, id, "edited", "fields: " + Object.keys(fields).join(", ") + (old.state === "approved" ? "; returned to pending" : ""), now);
    return nu;
  };
  S.approve = function (st, id, reviewTicked, reviewNote, now) {
    var it = S.find(st, id);
    if (!it) throw new Error("no such item");
    if (it.state !== "pending") throw new Error("only a pending item can be approved (this one is " + it.state + ")");
    var c = I.canApprove(it, reviewTicked);
    if (!c.ok) throw new Error("cannot approve: " + c.why.join("; "));
    var t = DT.stamp(now);
    if (it.rights.status === "review") it.rights_review = { ticked: true, at: t, note: String(reviewNote || "").slice(0, 300) };
    it.state = "approved"; it.approved_at = t;
    event(st, id, "approved", "rights " + it.rights.status, now);
    return it;
  };
  S.unapprove = function (st, id, now) {
    var it = S.find(st, id);
    if (!it || it.state !== "approved") throw new Error("only an approved item can be moved back to pending");
    it.state = "pending"; it.approved_at = null; it.rights_review = null;
    event(st, id, "unapproved", "", now);
    return it;
  };
  S.reject = function (st, id, reason, now) {
    reason = String(reason || "").trim();
    if (!reason) throw new Error("a rejection needs a reason (kept private)");
    var it = S.find(st, id);
    if (!it) throw new Error("no such item");
    if (["pending", "approved"].indexOf(it.state) < 0) throw new Error("only a pending or approved item can be rejected");
    it.state = "rejected"; it.rejection_reason = reason.slice(0, 500); it.approved_at = null; it.rights_review = null;
    event(st, id, "rejected", "", now);
    return it;
  };
  S.restore = function (st, id, now) {
    var it = S.find(st, id);
    if (!it || it.state !== "rejected") throw new Error("only a rejected item can be restored");
    it.state = "pending"; it.rejection_reason = null;
    event(st, id, "restored", "", now);
    return it;
  };
  S.queue = function (st) { return st.items.filter(function (it) { return it.state === "approved" && !I.publishProblems(it).length; }); };
  S.heldBack = function (st) {
    return st.items.filter(function (it) { return it.state === "approved"; }).map(function (it) { return [it, I.publishProblems(it)]; })
      .filter(function (x) { return x[1].length; });
  };
  S.publicPreview = function (st) {
    return S.queue(st).map(function (it) {
      var r = I.publicRecord(it, it.approved_at), bad = I.validatePublic(r);
      if (bad.length) throw new Error("a public record failed validation: " + bad.join("; "));
      return r;
    });
  };
  S.counts = function (st) {
    var c = {}; I.STATES.forEach(function (s) { c[s] = 0; });
    st.items.forEach(function (it) { c[it.state] = (c[it.state] || 0) + 1; });
    return c;
  };
  S.checkState = function (st) {
    if (!st || st.schema_version !== NA.SCHEMA_VERSION || !Array.isArray(st.items) || !Array.isArray(st.events)) throw new Error("the vault's contents are not a News Admin database");
    st.items.forEach(function (it) { var bad = I.checkItem(it); if (bad.length) throw new Error("the vault holds a malformed item (" + bad[0] + ")"); });
    if (st.directory !== null) D.fromDoc(st.directory);
    if (st.signing !== undefined) G.checkRecord(st.signing);
    return st;
  };

  // ------------------------------------------------------------------------------------------------ saved feed import
  /*
   * Untrusted input. The file is decoded as UTF-8 text (fatal on invalid bytes) and read with small, bounded regular-expression
   * scanners. Nothing in it is executed, rendered as HTML or fetched: no DOM parsing, no HTML insertion, no links followed.
   *   XML:  RSS 2.0 <item> or Atom <entry> elements. A DOCTYPE or ENTITY declaration is refused (no entity expansion).
   *   HTML: a page saved from the browser ("Save as"). Script, style, noscript, template, iframe, object and comment blocks are
   *         dropped first; then the first table whose header names at least two known columns is read (NSE announcements table),
   *         or else BSE announcement blocks "Company - 500114 - Subject ... Exchange Disseminated Time dd-mm-yyyy hh:mm:ss".
   */
  var F = NA.feeds = { MAX_BYTES: 5 * 1024 * 1024, MAX_RECORDS: 500, MAX_FIELD: 2000, EXCHANGES: ["NSE", "BSE"] };
  var XML_ENTITIES = { amp: "&", lt: "<", gt: ">", quot: "\"", apos: "'", nbsp: " " };
  F.decodeEntities = function (s) {
    return String(s).replace(/&(#x[0-9a-fA-F]{1,6}|#\d{1,7}|[a-zA-Z]{2,8});/g, function (m, e) {
      if (e[0] === "#") {
        var n = e[1] === "x" || e[1] === "X" ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10);
        if (!(n > 0 && n <= 0x10ffff) || (n >= 0xd800 && n <= 0xdfff) || n < 32 && [9, 10, 13].indexOf(n) < 0) return " ";
        return String.fromCodePoint(n);
      }
      return Object.prototype.hasOwnProperty.call(XML_ENTITIES, e.toLowerCase()) ? XML_ENTITIES[e.toLowerCase()] : m;
    });
  };
  /*
   * Linear-time scanning. Every search below moves forward through the text with indexOf, or uses a pattern whose repeated part
   * cannot cross a "<" or ">", so no input - however crafted - makes the parser revisit the same text many times (no "ReDoS").
   * `lo` is an ASCII-only lower-case copy of the text, so positions in `lo` and the text always match.
   */
  function lowerAscii(s) { return s.replace(/[A-Z]+/g, function (m) { return m.toLowerCase(); }); }
  function isBoundary(c) { return c === ">" || c === "/" || c === " " || c === "\t" || c === "\n" || c === "\r" || c === "\f"; }
  /* elements named `name` between from and to: [{start, attrs, inner:[a,b], end}]; unclosed or over-long elements are skipped */
  function elements(text, lo, name, from, to, maxLen, maxCount) {
    var out = [], pos = from, open = "<" + name, close = "</" + name;
    while (pos < to) {
      var i = lo.indexOf(open, pos);
      if (i < 0 || i >= to) break;
      if (!isBoundary(lo.charAt(i + open.length))) { pos = i + 1; continue; }
      var gt = lo.indexOf(">", i);
      if (gt < 0 || gt >= to) break;
      if (gt - i > 2000) { pos = gt + 1; continue; }
      if (lo.charAt(gt - 1) === "/") { out.push({ start: i, attrs: text.slice(i, gt + 1), inner: [gt + 1, gt + 1], end: gt + 1 }); pos = gt + 1; }
      else {
        var c = lo.indexOf(close, gt + 1);
        while (c >= 0 && c < to && !isBoundary(lo.charAt(c + close.length))) c = lo.indexOf(close, c + 1);
        if (c < 0 || c >= to) break;                    // no closing tag anywhere after this point: nothing further can close either
        var ce = lo.indexOf(">", c);
        if (ce < 0 || ce >= to) break;
        if (ce + 1 - i <= maxLen) out.push({ start: i, attrs: text.slice(i, gt + 1), inner: [gt + 1, c], end: ce + 1 });
        pos = ce + 1;
      }
      if (maxCount && out.length > maxCount) throw new Error("too_many_records: more than " + (maxCount - 1) + " (limit " + F.MAX_RECORDS + "); save a shorter feed or page");
    }
    return out;
  }
  F._elements = elements;
  function firstInner(text, lo, name, maxLen) {
    var e = elements(text, lo, name, 0, text.length, maxLen || 20000, 0);
    return e.length ? text.slice(e[0].inner[0], e[0].inner[1]) : "";
  }
  function unwrapCdata(s) {
    var out = [], pos = 0;
    for (;;) {
      var i = s.indexOf("<![CDATA[", pos);
      if (i < 0) { out.push(s.slice(pos)); break; }
      out.push(s.slice(pos, i));
      var j = s.indexOf("]]>", i + 9);
      if (j < 0) { out.push(s.slice(i + 9)); break; }
      out.push(s.slice(i + 9, j));
      pos = j + 3;
    }
    return out.join("");
  }
  function stripTags(s) { return String(s).replace(/<br\s*\/?>/gi, "\n").replace(/<\/(p|div|li|tr)>/gi, "\n").replace(/<[^<>]{0,2000}>/g, " "); }
  /* plain text of a fragment: CDATA unwrapped, entities decoded twice (feeds often double-escape), tags removed after each
     decoding, and any "<" that could still start markup neutralised to "\u2039". The result is only ever shown as text. */
  function neutral(s) { return s.replace(/<(?=[A-Za-z!\/?])/g, "\u2039"); }
  function textOf(fragment) {
    var s = unwrapCdata(String(fragment || "").slice(0, 60000));
    s = stripTags(F.decodeEntities(stripTags(F.decodeEntities(stripTags(s)))));
    s = s.replace(/<(?=[A-Za-z!\/?])/g, "\u2039");
    return T.clean(s).slice(0, F.MAX_FIELD);
  }
  function firstTag(block, names) {
    var lo = lowerAscii(block);
    for (var i = 0; i < names.length; i++) {
      var inner = firstInner(block, lo, names[i].toLowerCase(), 20000);
      if (inner) return inner;
    }
    return "";
  }
  function atomLink(block) {
    var lo = lowerAscii(block), e = elements(block, lo, "link", 0, block.length, 2000, 0);
    for (var i = 0; i < e.length; i++) {
      var m = e[i].attrs.match(/\bhref\s*=\s*["']([^"'<>]{1,600})["']/i);
      if (m) return F.decodeEntities(m[1]).trim();
    }
    return "";
  }
  F.safeUrl = function (u) {
    u = T.oneLine(F.decodeEntities(u || ""));
    if (!u) return "";
    if (/^http:\/\/(nsearchives\.nseindia\.(com|in)|archives\.nseindia\.com|www\.nseindia\.(com|in)|www\.bseindia\.com|bseindia\.com)\//i.test(u))
      u = "https://" + u.slice(7);
    if (!/^https:\/\/[^\s<>"'\\]+$/i.test(u) || u.length > T.MAX_URL) return "";
    var parsed;
    try { parsed = new URL(u); } catch (e) { return ""; }
    // an imported exchange record may only link to the exchanges' own sites: no credentials, no other hosts, no odd ports
    if (parsed.username || parsed.password || parsed.port || !/^(?:[a-z0-9-]+\.)*(nseindia\.com|nseindia\.in|bseindia\.com)$/.test(parsed.hostname)) return "";
    return u;
  };
  function detectExchange(text) {
    var nse = /nseindia\.(com|in)|National Stock Exchange|NSE News/i.test(text), bse = /bseindia\.com|BSE Ltd|Bombay Stock Exchange|BSE - /i.test(text);
    return nse && !bse ? "NSE" : bse && !nse ? "BSE" : null;
  }
  F.decode = function (bytes) {
    if (bytes.byteLength > F.MAX_BYTES) throw new Error("too_large: the file has " + bytes.byteLength + " bytes (limit " + F.MAX_BYTES + ")");
    if (bytes.byteLength === 0) throw new Error("empty: the file is empty");
    var u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    for (var i = 0; i < Math.min(u8.length, 4096); i++) if (u8[i] === 0) throw new Error("not_text: the file holds binary data");
    if (u8[0] === 0x50 && u8[1] === 0x4b) throw new Error("not_text: this is a ZIP/Office file, not a saved feed or page");
    var text;
    try { text = new TextDecoder("utf-8", { fatal: true }).decode(u8); }
    catch (e) {
      try { text = new TextDecoder("windows-1252", { fatal: true }).decode(u8); } catch (e2) { throw new Error("not_text: the file is not UTF-8 or Windows-1252 text"); }
    }
    if (text.indexOf("\u0000") >= 0) throw new Error("not_text: the file holds binary data");
    if (/[\u0080-\u009f]/.test(text)) throw new Error("not_text: the file is not UTF-8 or Windows-1252 text");
    return text.replace(/^﻿/, "");
  };
  F.kindOf = function (text) {
    var head = text.slice(0, 4000).replace(/^\s+/, "");
    if (/^<\?xml[\s\S]{0,300}?\?>\s*(<!--[\s\S]{0,2000}?-->\s*)*<(rss|feed|rdf:RDF)\b/i.test(head) || /^<(rss|feed|rdf:RDF)\b/i.test(head)) return "xml";
    if (/<html\b|<!doctype html|<table\b|<body\b/i.test(head) || /<table\b/i.test(text.slice(0, 400000))) return "html";
    return null;
  };
  function splitSubject(desc) {
    // "SBIPVTBNK : Some subject text" -> symbol + rest (only an all-caps token of symbol shape counts)
    var m = desc.match(/^([A-Z0-9][A-Z0-9&\-]{0,19})\s*:\s*([\s\S]+)$/);
    return m ? { symbol: m[1], rest: m[2].trim() } : { symbol: "", rest: desc };
  }
  function firstSentence(s, max) {
    // one line, cut at a word boundary; never split on full stops (exchange subjects contain abbreviations such as "Con. Call")
    s = T.oneLine(s);
    return s.length > max ? s.slice(0, max - 1).replace(/\s+\S*$/, "") + "…" : s;
  }
  function record(exchange, row, fields, warnings) {
    var d = I.newDraft({ kind: "exchange_announcement", source_name: exchange });
    d.origin = { input: "feed:" + exchange.toLowerCase(), row: row };
    d.company = T.oneLine(fields.company).slice(0, T.MAX_COMPANY);
    d.symbol = T.oneLine(fields.symbol).toUpperCase();
    if (d.symbol && !SYMBOL_RE.test(d.symbol)) { warnings.push("symbol '" + d.symbol.slice(0, 20) + "' is not an NSE symbol shape; ignored"); d.symbol = ""; }
    var subject = T.oneLine(fields.subject || "");
    d.source_headline = firstSentence(subject, 200);
    var details = T.clean(fields.details || "");
    // the subject is kept once: as the source headline. Details that only repeat it are dropped, so the exchange's own subject
    // can serve as the headline without tripping the copy check against itself.
    if (details && (T.normaliseHeadline(details) === T.normaliseHeadline(subject) || T.normaliseHeadline(details) === T.normaliseHeadline(fields.symbol + " " + subject))) details = "";
    if (subject.length > 200 && !details) details = subject;
    if (details.length > T.MAX_SOURCE_TEXT) { details = details.slice(0, T.MAX_SOURCE_TEXT - 1).replace(/\s+\S*$/, "") + "…"; warnings.push("details shortened to " + T.MAX_SOURCE_TEXT + " characters (only facts are kept, never the full filing)"); }
    d.source_text = details;
    d.source_url = F.safeUrl(fields.link);
    if (fields.link && !d.source_url) warnings.push("link was not an https web address and was dropped: add the original link");
    if (!d.source_url) warnings.push("no link in the feed: add the original https link before approving");
    var w = DT.parseWhen(fields.date || "");
    d.published_at = w.published_at;
    if (w.problem) warnings.push(w.problem); else if (!w.time_known) warnings.push("time_not_given: only the date will be shown");
    if (fields.code) warnings.push("BSE scrip code " + fields.code + " is not an NSE symbol: pick the NSE symbol from the candidates");
    d.warnings = warnings;
    return d;
  }
  function parseXml(text, exchange, out) {
    if (/<!DOCTYPE|<!ENTITY|<!ELEMENT|<!ATTLIST/i.test(text)) throw new Error("unsafe_xml: the file declares a DOCTYPE or ENTITY; refused (no entity expansion)");
    if (/<\?xml-stylesheet/i.test(text)) out.warnings.push("an xml-stylesheet instruction was ignored");
    var lo = lowerAscii(text);
    var found = elements(text, lo, "item", 0, text.length, 60000, F.MAX_RECORDS + 1);
    if (!found.length) found = elements(text, lo, "entry", 0, text.length, 60000, F.MAX_RECORDS + 1);
    var blocks = found.map(function (e) { return text.slice(e.start, e.end); });
    if (!blocks.length) throw new Error("no_records: no <item> or <entry> elements were found; is this a saved RSS feed?");
    if (blocks.length > F.MAX_RECORDS) throw new Error("too_many_records: " + blocks.length + " records (limit " + F.MAX_RECORDS + "); save a shorter feed");
    blocks.forEach(function (b, i) {
      var title = textOf(firstTag(b, ["title"])), desc = textOf(firstTag(b, ["description", "summary", "content"]));
      var link = textOf(firstTag(b, ["link"])) || atomLink(b) || textOf(firstTag(b, ["guid"]));
      var date = textOf(firstTag(b, ["pubDate", "dc:date", "published", "updated"]));
      var sym = textOf(firstTag(b, ["symbol", "nse:symbol"])), warnings = [];
      var split = splitSubject(desc);
      var company = title, subject = split.rest;
      // BSE-style titles "Company - 500114 - Subject"
      var bse = title.match(/^(.+?)\s+-\s+(\d{6})\s+-\s+(.+)$/);
      var code = "";
      if (bse) { company = bse[1]; code = bse[2]; subject = bse[3]; }
      if (!subject) subject = title;
      out.records.push(record(exchange, i + 1, { company: company, symbol: sym || split.symbol, subject: subject, details: subject === desc ? "" : desc,
        link: link, date: date, code: code }, warnings));
    });
  }
  var HEADER_MAP = { "symbol": "symbol", "company name": "company", "company": "company", "subject": "subject", "details": "details",
    "broadcast date/time": "date", "broadcast date time": "date", "broadcast date": "date", "date": "date", "attachment": "link",
    "attachment link": "link", "link": "link", "security code": "code", "scrip code": "code", "security name": "company", "headline": "subject",
    "announcement": "subject", "exchange disseminated time": "date" };
  /* drop comments and every element whose content is not page text. Raw-text elements (script, style, iframe, textarea,
     title, noscript, xmp, noembed, noframes, plaintext) run to their closing tag, or to the end of the page when unclosed - as
     a browser reads them. Other non-text elements (svg, math, object, embed, template, select) are dropped to their closing
     tag, or only the opening tag when unclosed. Linear: one forward pass. */
  var RAW_TEXT = ["script", "style", "iframe", "textarea", "title", "noscript", "xmp", "noembed", "noframes", "plaintext"];
  function cleanHtml(text) {
    var lo = lowerAscii(text), out = [], pos = 0, re = /<(!--|script|style|iframe|textarea|title|noscript|xmp|noembed|noframes|plaintext|template|object|embed|svg|math|select)(?=[\s>\/]|$)|<!--/g, m;
    re.lastIndex = 0;
    while ((m = re.exec(lo))) {
      var i = m.index;
      if (i < pos) { re.lastIndex = pos; continue; }
      out.push(text.slice(pos, i), " ");
      var end;
      if (m[0] === "<!--" || m[1] === "!--") {
        end = lo.indexOf("-->", i + 4);
        end = end < 0 ? text.length : end + 3;
      } else {
        var name = m[1], gt = lo.indexOf(">", i), raw = RAW_TEXT.indexOf(name) >= 0;
        if (gt < 0) { end = text.length; }
        else if (lo.charAt(gt - 1) === "/" && !raw) { end = gt + 1; }
        else {
          var c = lo.indexOf("</" + name, gt + 1);
          if (c < 0) end = raw ? text.length : gt + 1;
          else { var ce = lo.indexOf(">", c); end = ce < 0 ? text.length : ce + 1; }
        }
      }
      pos = end;
      re.lastIndex = end;
      if (end >= text.length) break;
    }
    if (pos < text.length) out.push(text.slice(pos));
    return out.join("");
  }
  F._cleanHtml = cleanHtml;
  function cellsOf(rowHtml) {
    var lo = lowerAscii(rowHtml);
    var cells = elements(rowHtml, lo, "td", 0, rowHtml.length, 40000, 0).concat(elements(rowHtml, lo, "th", 0, rowHtml.length, 40000, 0))
      .sort(function (a, b) { return a.start - b.start; });
    return cells.map(function (e) {
      var inner = rowHtml.slice(e.inner[0], e.inner[1]), href = "";
      var a = inner.match(/<a\b[^<>]{0,2000}?\bhref\s*=\s*["']([^"'<>]{1,700})["']/i);
      if (a) href = F.decodeEntities(a[1]);
      return { text: textOf(inner), href: href };
    });
  }
  function parseHtml(text, exchange, out) {
    var html = cleanHtml(text), hlo = lowerAscii(html);
    var tables = elements(html, hlo, "table", 0, html.length, 4000000, 201).map(function (e) { return html.slice(e.start, e.end); });
    for (var t = 0; t < tables.length; t++) {
      var tlo = lowerAscii(tables[t]);
      var rows = elements(tables[t], tlo, "tr", 0, tables[t].length, 200000, F.MAX_RECORDS + 2).map(function (e) { return tables[t].slice(e.start, e.end); });
      if (rows.length < 2) continue;
      var header = cellsOf(rows[0]).map(function (c) { return HEADER_MAP[c.text.toLowerCase().replace(/\s+/g, " ").replace(/:$/, "").trim()] || null; });
      if (header.filter(Boolean).length < 2) continue;
      var data = rows.slice(1);
      if (data.length > F.MAX_RECORDS) throw new Error("too_many_records: " + data.length + " rows (limit " + F.MAX_RECORDS + ")");
      data.forEach(function (r, i) {
        var cells = cellsOf(r);
        if (!cells.length || cells.every(function (c) { return !c.text; })) return;
        var f = {};
        header.forEach(function (key, j) {
          if (!key || !cells[j] || f[key]) return;
          f[key] = key === "link" ? (cells[j].href || cells[j].text) : cells[j].text;
          if (key !== "link" && !f.link && cells[j].href && /\.pdf(\?|$)|AttachLive|corporate\//i.test(cells[j].href)) f.link = cells[j].href;
        });
        if (!f.link) cells.forEach(function (c) { if (!f.link && c.href && /\.pdf(\?|$)|AttachLive|\/corporate\//i.test(c.href)) f.link = c.href; });
        out.records.push(record(exchange, i + 2, f, []));
      });
      if (out.records.length) { out.format = "html-table"; return; }
    }
    // BSE blocks in the page text
    var plain = T.clean(neutral(stripTags(F.decodeEntities(stripTags(F.decodeEntities(stripTags(html.replace(/<a\b[^<>]{0,2000}?\bhref\s*=\s*["']([^"'<>\]\[]{1,700})["'][^<>]{0,500}>/gi, function (m, h) { return " [[LINK " + h + "]] "; }))))))));
    var lines = plain.split("\n").map(function (l) { return l.trim(); }).filter(Boolean);
    var head = /^(.+?)\s+-\s+(\d{6})\s+-\s+(.+)$/, blocks = [], cur = null;
    lines.forEach(function (l, n) {
      var m = l.length <= 600 ? l.match(head) : null;
      if (m && l.indexOf("[[LINK") < 0) { cur = { row: n + 1, company: m[1], code: m[2], subject: m[3], body: [] }; blocks.push(cur); }
      else if (cur) cur.body.push(l);
    });
    if (!blocks.length) throw new Error("no_records: no announcements table or BSE announcement blocks were found in this page");
    if (blocks.length > F.MAX_RECORDS) throw new Error("too_many_records: " + blocks.length + " (limit " + F.MAX_RECORDS + ")");
    blocks.forEach(function (b) {
      var body = b.body.join("\n");
      var tm = body.match(/Exchange\s+Disseminated\s+Time\s*:?\s*(\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}(?::\d{2})?)/i) ||
        body.match(/Exchange\s+Received\s+Time\s*:?\s*(\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}(?::\d{2})?)/i);
      var links = [], lm, lre = /\[\[LINK ([^\]]+)\]\]/g;
      while ((lm = lre.exec(body))) links.push(F.decodeEntities(lm[1]));
      var pdf = links.find(function (h) { return /\.pdf(\?|$)|AttachLive/i.test(h); }) || "";
      var details = body.replace(/\[\[LINK [^\]]+\]\]/g, " ").replace(/Exchange\s+(Received|Disseminated)\s+Time\s*:?\s*\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}(:\d{2})?/gi, "")
        .replace(/Time\s+Taken\s*:?\s*\d{2}:\d{2}:\d{2}/gi, "");
      out.records.push(record(exchange, b.row, { company: b.company, code: b.code, subject: b.subject, details: details, link: pdf, date: tm ? tm[1] : "" }, []));
    });
    out.format = "html-bse-blocks";
  }
  /* bytes (ArrayBuffer/Uint8Array) + the exchange the owner says it came from -> {records, problems, warnings, format, detected} */
  F.parse = function (bytes, exchange) {
    if (F.EXCHANGES.indexOf(exchange) < 0) throw new Error("choose NSE or BSE");
    var text = F.decode(bytes);
    if (/<!ENTITY|<!ELEMENT|<!ATTLIST|<!DOCTYPE[^>]{0,500}\[|<!DOCTYPE(?!\s+html[\s>])/i.test(text.slice(0, 400000)))
      throw new Error("unsafe_xml: the file declares a DOCTYPE or ENTITY; refused (no entity expansion)");
    var kind = F.kindOf(text);
    if (!kind) throw new Error("unknown_format: not a saved RSS/Atom feed or HTML page");
    var detected = detectExchange(text.slice(0, 200000));
    if (detected && detected !== exchange) throw new Error("exchange_mismatch: this file looks like a " + detected + " file, but " + exchange + " was chosen");
    var out = { records: [], problems: [], warnings: [], format: kind, detected: detected };
    if (!detected) out.warnings.push("the file does not name its exchange; " + exchange + " is used as you chose");
    if (kind === "xml") parseXml(text, exchange, out); else parseHtml(text, exchange, out);
    return out;
  };

  // ------------------------------------------------------------------------------------------------ vault (WebCrypto)
  var V = NA.vault = {
    FORMAT: "stocklens-news-admin-web", VERSION: 1,
    ITERATIONS: 600000,            // used for every new key
    MIN_ITERATIONS: 600000,        // a vault asking for fewer is refused (no weakened files)
    MAX_ITERATIONS: 2000000,       // a vault asking for more is refused (no hour-long "open" used as a denial of service)
    MIN_PASSWORD: 12, MAX_PASSWORD: 256,
    MAX_BYTES: 50 * 1024 * 1024,   // vault file text
    MAX_PLAIN: 64 * 1024 * 1024,   // decompressed database; decompression stops as soon as it is exceeded
    SALT_BYTES: 16, IV_BYTES: 12, RAW_KEY_BYTES: 32, TAG_BYTES: 16, MIN_GZIP_BYTES: 18
  };
  V.WRAPPED_BYTES = V.RAW_KEY_BYTES + V.TAG_BYTES;
  V.MAX_CIPHERTEXT = Math.floor(V.MAX_BYTES / 4) * 3;
  var KEY_AAD = utf8("stocklens-news-admin-web data key v1");
  var B64_RE = /^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/;
  function b64(u8) { var s = ""; u8 = new Uint8Array(u8); for (var i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000)); return btoa(s); }
  function unb64(s) {
    if (typeof s !== "string" || !B64_RE.test(s)) throw new Error("cannot open: the file is damaged");
    var bin = atob(s), u8 = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
    return u8;
  }
  V._b64 = b64; V._unb64 = unb64;
  function rand(n) { var u = new Uint8Array(n); root.crypto.getRandomValues(u); return u; }
  async function gzip(u8) { var cs = new CompressionStream("gzip"); return new Uint8Array(await new Response(new Blob([u8]).stream().pipeThrough(cs)).arrayBuffer()); }
  /* gzip -> bytes, refusing more than `limit` bytes of output. Reading stops (and the stream is cancelled) as soon as the limit is
     passed, so a small "decompression bomb" can never allocate more than limit + one chunk. */
  async function gunzipLimited(u8, limit) {
    if (u8.length < V.MIN_GZIP_BYTES || u8[0] !== 0x1f || u8[1] !== 0x8b || u8[2] !== 0x08) throw new Error("cannot open: the vault's contents are damaged");
    var reader = new Blob([u8]).stream().pipeThrough(new DecompressionStream("gzip")).getReader();
    var chunks = [], total = 0;
    try {
      for (;;) {
        var r = await reader.read();
        if (r.done) break;
        total += r.value.length;
        if (total > limit) {
          try { await reader.cancel(); } catch (e) { /* already failed */ }
          throw new Error("cannot open: the vault's contents are larger than " + Math.round(limit / 1048576) + " MB (refused)");
        }
        chunks.push(r.value);
      }
    } catch (e) {
      if (/larger than/.test(e.message)) throw e;
      throw new Error("cannot open: the vault's contents are damaged");
    }
    var out = new Uint8Array(total), off = 0;
    chunks.forEach(function (c) { out.set(c, off); off += c.length; });
    return out;
  }
  V._gunzipLimited = gunzipLimited;
  V.passwordProblems = function (pw, confirm) {
    var p = [];
    if (typeof pw !== "string" || pw.length < V.MIN_PASSWORD) p.push("The password must be at least " + V.MIN_PASSWORD + " characters.");
    else if (pw.length > V.MAX_PASSWORD) p.push("The password must be at most " + V.MAX_PASSWORD + " characters.");
    else if (new Set(pw).size < 5) p.push("The password needs more variety (at least 5 different characters).");
    if (confirm !== undefined && pw !== confirm) p.push("The two passwords do not match.");
    return p;
  };
  async function kek(password, salt, iterations) {
    if (!(salt instanceof Uint8Array) || salt.length !== V.SALT_BYTES) throw new Error("cannot open: unsupported or damaged vault");
    if (!Number.isInteger(iterations) || iterations < V.MIN_ITERATIONS || iterations > V.MAX_ITERATIONS) throw new Error("cannot open: unsupported or damaged vault");
    var base = await subtle.importKey("raw", utf8(password), "PBKDF2", false, ["deriveKey"]);
    return subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt: salt, iterations: iterations }, base, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  }
  async function wrapNew(password, raw) {
    var salt = rand(V.SALT_BYTES), iv = rand(V.IV_BYTES);
    var wrapped = new Uint8Array(await subtle.encrypt({ name: "AES-GCM", iv: iv, additionalData: KEY_AAD }, await kek(password, salt, V.ITERATIONS), raw));
    var dataKey = await subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt", "wrapKey", "unwrapKey"]);
    raw.fill(0);
    return { dataKey: dataKey, kdf: { name: "PBKDF2", hash: "SHA-256", iterations: V.ITERATIONS, salt: b64(salt) }, key: { iv: b64(iv), wrapped: b64(wrapped) } };
  }
  /* -> key object {dataKey (CryptoKey, not extractable), wrapping info} */
  V.createKey = async function (password) {
    var bad = V.passwordProblems(password);
    if (bad.length) throw new Error(bad[0]);
    return wrapNew(password, rand(V.RAW_KEY_BYTES));
  };
  /* same data key, new password; `blobText` is a vault sealed with the current key (proves the old password) */
  V.rewrap = async function (oldPassword, key, newPassword, blobText) {
    var bad = V.passwordProblems(newPassword);
    if (bad.length) throw new Error(bad[0]);
    var doc = parseDoc(blobText);
    var raw = await unwrapRaw(doc, oldPassword);
    return wrapNew(newPassword, raw);
  };
  function headerOf(key, createdAt) {
    return { format: V.FORMAT, version: V.VERSION, created_at: createdAt, kdf: key.kdf, key: key.key };
  }
  function aad(h) { return utf8(JSON.stringify({ created_at: h.created_at, format: h.format, kdf: { hash: h.kdf.hash, iterations: h.kdf.iterations, name: h.kdf.name, salt: h.kdf.salt }, key: { iv: h.key.iv, wrapped: h.key.wrapped }, version: h.version })); }
  async function sealCompressed(key, gz, now) {
    var h = headerOf(key, DT.stamp(now));
    var iv = rand(V.IV_BYTES);
    var ct = new Uint8Array(await subtle.encrypt({ name: "AES-GCM", iv: iv, additionalData: aad(h) }, key.dataKey, gz));
    if (ct.length > V.MAX_CIPHERTEXT) throw new Error("the vault would be larger than " + Math.round(V.MAX_BYTES / 1048576) + " MB; not saved");
    return JSON.stringify(Object.assign({}, h, { data: { iv: b64(iv), ciphertext: b64(ct) } }));
  }
  V._sealCompressed = sealCompressed;           // tests only: seal arbitrary compressed bytes (to build hostile vaults)
  /* state -> vault file text (JSON). Only ciphertext of the state leaves memory. */
  V.seal = async function (key, state, now) {
    var plain = utf8(JSON.stringify(state));
    if (plain.length > V.MAX_PLAIN) throw new Error("the vault's contents would be larger than " + Math.round(V.MAX_PLAIN / 1048576) + " MB; not saved");
    return sealCompressed(key, await gzip(plain), now);
  };
  function exactKeys(o, keys) { return !!o && typeof o === "object" && !Array.isArray(o) && Object.keys(o).sort().join(",") === keys.slice().sort().join(","); }
  /* Structural checks before any cryptography: exact fields, the KDF policy, strict base64 and every length. */
  function parseDoc(text) {
    if (typeof text !== "string" || text.length > V.MAX_BYTES) throw new Error("cannot open: not a News Admin vault (or too large)");
    var doc;
    try { doc = JSON.parse(text); } catch (e) { throw new Error("cannot open: not a News Admin vault"); }
    if (!doc || typeof doc !== "object" || doc.format !== V.FORMAT) throw new Error("cannot open: not a News Admin vault");
    if (doc.version !== V.VERSION) throw new Error("cannot open: made by a newer or unknown version");
    if (!exactKeys(doc, ["format", "version", "created_at", "kdf", "key", "data"]) || !exactKeys(doc.kdf, ["name", "hash", "iterations", "salt"]) ||
      !exactKeys(doc.key, ["iv", "wrapped"]) || !exactKeys(doc.data, ["iv", "ciphertext"]) || typeof doc.created_at !== "string" || !STAMP_RE.test(doc.created_at))
      throw new Error("cannot open: unsupported or damaged vault");
    if (doc.kdf.name !== "PBKDF2" || doc.kdf.hash !== "SHA-256") throw new Error("cannot open: unsupported key settings (only PBKDF2-SHA-256)");
    if (!Number.isInteger(doc.kdf.iterations) || doc.kdf.iterations < V.MIN_ITERATIONS || doc.kdf.iterations > V.MAX_ITERATIONS)
      throw new Error("cannot open: unsupported key settings (PBKDF2 rounds must be between " + V.MIN_ITERATIONS + " and " + V.MAX_ITERATIONS + ")");
    var b = { salt: unb64(doc.kdf.salt), keyIv: unb64(doc.key.iv), wrapped: unb64(doc.key.wrapped), dataIv: unb64(doc.data.iv) };
    if (b.salt.length !== V.SALT_BYTES || b.keyIv.length !== V.IV_BYTES || b.dataIv.length !== V.IV_BYTES || b.wrapped.length !== V.WRAPPED_BYTES)
      throw new Error("cannot open: the file is damaged (wrong field length)");
    if (typeof doc.data.ciphertext !== "string" || doc.data.ciphertext.length > Math.ceil(V.MAX_CIPHERTEXT / 3) * 4) throw new Error("cannot open: the file is too large");
    b.ciphertext = unb64(doc.data.ciphertext);
    if (b.ciphertext.length < V.TAG_BYTES + V.MIN_GZIP_BYTES || b.ciphertext.length > V.MAX_CIPHERTEXT) throw new Error("cannot open: the file is damaged (wrong field length)");
    doc._bytes = b;
    return doc;
  }
  V._parseDoc = parseDoc;
  async function unwrapRaw(doc, password) {
    var raw;
    try { raw = new Uint8Array(await subtle.decrypt({ name: "AES-GCM", iv: doc._bytes.keyIv, additionalData: KEY_AAD }, await kek(password, doc._bytes.salt, doc.kdf.iterations), doc._bytes.wrapped)); }
    catch (e) { throw new Error("cannot open: wrong password or damaged file"); }
    if (raw.length !== V.RAW_KEY_BYTES) throw new Error("cannot open: wrong password or damaged file");
    return raw;
  }
  /* vault file text + password -> {key, state} */
  V.open = async function (text, password) {
    var doc = parseDoc(text);
    if (typeof password !== "string" || !password || password.length > V.MAX_PASSWORD) throw new Error("cannot open: wrong password or damaged file");
    var raw = await unwrapRaw(doc, password);
    var dataKey = await subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt", "wrapKey", "unwrapKey"]);
    raw.fill(0);
    var gz;
    try { gz = new Uint8Array(await subtle.decrypt({ name: "AES-GCM", iv: doc._bytes.dataIv, additionalData: aad(doc) }, dataKey, doc._bytes.ciphertext)); }
    catch (e) { throw new Error("cannot open: wrong password or damaged file"); }
    var plain = await gunzipLimited(gz, V.MAX_PLAIN);
    var state;
    try { state = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(plain)); } catch (e) { throw new Error("cannot open: the vault's contents are damaged"); }
    S.checkState(state);
    return { key: { dataKey: dataKey, kdf: { name: doc.kdf.name, hash: doc.kdf.hash, iterations: doc.kdf.iterations, salt: doc.kdf.salt }, key: { iv: doc.key.iv, wrapped: doc.key.wrapped } }, state: state };
  };
  /* in-memory lock: state sealed with the same key, then the caller drops key and state */
  V.lockInMemory = async function (key, state) { return V.seal(key, state); };


  // ------------------------------------------------------------------------------------------------ publication (signed snapshots)
  /*
   * A publication is a full snapshot of the approved public records, signed with the owner's ECDSA P-256 key:
   *   {format, version, payload:{audience, key_id, sequence, exported_at, count, items}, payload_sha256, signature, public_key}
   * The file text is the canonical JSON of that object (keys sorted, no whitespace), so a reader can insist on the exact bytes:
   * no duplicate keys, no extra whitespace, nothing a second parser could read differently. The website build (Python) applies
   * the same rules and decides about replay against state the news token cannot write (REPLAY_PROTECTION.md).
   */
  var P = NA.publication = {
    FORMAT: "stocklens-news-publication", VERSION: 1, AUDIENCE: "getstocklens.in",
    MAX_BYTES: 4 * 1024 * 1024, MAX_ITEMS: 5000, MAX_AGE_HOURS: 96, MAX_FUTURE_MINUTES: 10,
    TOP_KEYS: ["format", "version", "payload", "payload_sha256", "signature", "public_key"],
    PAYLOAD_KEYS: ["audience", "key_id", "sequence", "exported_at", "count", "items"],
    KEY_ID_RE: /^k_[0-9a-f]{16}$/, SHA_RE: /^[0-9a-f]{64}$/, SPKI_B64_LEN: 124, SIG_BYTES: 64
  };
  /* canonical JSON: sorted keys, no whitespace; only strings, safe integers, booleans, null, arrays and plain objects */
  P.canonical = function canon(v) {
    if (v === null) return "null";
    if (typeof v === "string") return JSON.stringify(v);
    if (typeof v === "boolean") return v ? "true" : "false";
    if (typeof v === "number") { if (!Number.isSafeInteger(v)) throw new Error("canonical: only safe integers are allowed"); return String(v); }
    if (Array.isArray(v)) return "[" + v.map(canon).join(",") + "]";
    if (typeof v === "object" && Object.getPrototypeOf(v) === Object.prototype) {
      return "{" + Object.keys(v).sort().map(function (k) { return JSON.stringify(k) + ":" + canon(v[k]); }).join(",") + "}";
    }
    throw new Error("canonical: unsupported value");
  };
  P.keyIdOf = async function (spkiBytes) { return "k_" + (await NA.sha256Hex(spkiBytes)).slice(0, 16); };
  /* newest first; ties by id, so every export of the same items has the same order */
  P.sortItems = function (items) {
    return items.slice().sort(function (a, b) {
      var x = String(a.published_at), y = String(b.published_at);
      return x < y ? 1 : x > y ? -1 : (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
    });
  };
  /* text -> {doc, problems}. Structure and every record only; no cryptography (see P.verify). */
  P.parse = function (text) {
    if (typeof text !== "string") return { doc: null, problems: ["not_text"] };
    if (utf8(text).length > P.MAX_BYTES) return { doc: null, problems: ["too_large: over " + P.MAX_BYTES + " bytes"] };
    var doc;
    try { doc = JSON.parse(text); } catch (e) { return { doc: null, problems: ["not_json: the file is not valid JSON"] }; }
    var p = P.shapeProblems(doc);
    if (p.length) return { doc: null, problems: p };
    var canonical;
    try { canonical = P.canonical(doc); } catch (e) { return { doc: null, problems: ["not_canonical: " + e.message] }; }
    if (canonical !== text) return { doc: null, problems: ["not_canonical: the file is not in the exact signed form (edited, re-formatted or holds duplicate keys)"] };
    return { doc: doc, problems: [] };
  };
  P.shapeProblems = function (doc) {
    if (!exactKeys(doc, P.TOP_KEYS)) return ["envelope: the top-level fields must be exactly " + P.TOP_KEYS.join(", ")];
    var p = [];
    if (doc.format !== P.FORMAT) p.push("format: not a StockLens news publication");
    if (doc.version !== P.VERSION) p.push("version: unsupported");
    if (typeof doc.payload_sha256 !== "string" || !P.SHA_RE.test(doc.payload_sha256)) p.push("payload_sha256: not a SHA-256 hex digest");
    if (typeof doc.signature !== "string" || !B64_RE.test(doc.signature) || doc.signature.length !== 88) p.push("signature: not a 64-byte base64 signature");
    if (typeof doc.public_key !== "string" || !B64_RE.test(doc.public_key) || doc.public_key.length !== P.SPKI_B64_LEN) p.push("public_key: not a P-256 public key");
    var pl = doc.payload;
    if (!exactKeys(pl, P.PAYLOAD_KEYS)) { p.push("payload: the fields must be exactly " + P.PAYLOAD_KEYS.join(", ")); return p; }
    if (pl.audience !== P.AUDIENCE) p.push("audience: this publication is not for " + P.AUDIENCE);
    if (typeof pl.key_id !== "string" || !P.KEY_ID_RE.test(pl.key_id)) p.push("key_id: not valid");
    if (!Number.isSafeInteger(pl.sequence) || pl.sequence < 1) p.push("sequence: must be a positive integer");
    if (typeof pl.exported_at !== "string" || !STAMP_RE.test(pl.exported_at)) p.push("exported_at: not an IST timestamp");
    if (!Array.isArray(pl.items)) { p.push("items: must be a list"); return p; }
    if (pl.items.length > P.MAX_ITEMS) p.push("items: more than " + P.MAX_ITEMS);
    if (pl.count !== pl.items.length) p.push("count: does not match the number of items");
    var seen = new Set();
    for (var i = 0; i < pl.items.length && p.length < 20; i++) {
      var bad = I.validatePublic(pl.items[i]);
      if (bad.length) p.push("item " + (i + 1) + ": " + bad.join("; "));
      else if (seen.has(pl.items[i].id)) p.push("item " + (i + 1) + ": repeated id " + pl.items[i].id);
      else seen.add(pl.items[i].id);
    }
    return p;
  };
  function spkiOk(u8) {
    // DER SubjectPublicKeyInfo of an uncompressed P-256 point: fixed 26-byte prefix + 0x04 + X + Y
    var pre = "3059301306072a8648ce3d020106082a8648ce3d030107034200";
    return u8.length === 91 && hex(u8.slice(0, 26)) === pre && u8[26] === 4;
  }
  /* -> problems ([] when the hash, key id, optional pinned key and signature all check) */
  P.verify = async function (doc, pinnedPublicKey) {
    var p = [], spki;
    try { spki = unb64(doc.public_key); } catch (e) { return ["public_key: not base64"]; }
    if (!spkiOk(spki)) return ["public_key: not an uncompressed P-256 key"];
    if (pinnedPublicKey && doc.public_key !== pinnedPublicKey) return ["public_key: not the expected signing key"];
    if (await P.keyIdOf(spki) !== doc.payload.key_id) return ["key_id: does not match the public key"];
    var bytes = utf8(P.canonical(doc.payload));
    if (await NA.sha256Hex(bytes) !== doc.payload_sha256) return ["payload_sha256: the items were changed after signing"];
    var ok = false;
    try {
      var pub = await subtle.importKey("spki", spki, { name: "ECDSA", namedCurve: "P-256" }, false, ["verify"]);
      ok = await subtle.verify({ name: "ECDSA", hash: "SHA-256" }, pub, unb64(doc.signature), bytes);
    } catch (e) { ok = false; }
    if (!ok) p.push("signature: not valid for this content and key");
    return p;
  };
  /* new vs published: "new" | "same" | "older" | "conflict" */
  P.compareSequence = function (doc, remote) {
    if (!remote) return "new";
    var a = doc.payload.sequence, b = remote.payload.sequence;
    if (a > b) return "new";
    if (a === b) return doc.payload_sha256 === remote.payload_sha256 ? "same" : "conflict";
    return "older";
  };
  P.diff = function (items, oldItems) {
    var old = new Map((oldItems || []).map(function (r) { return [r.id, r]; })), now = new Set();
    var out = { added: [], changed: [], unchanged: [], removed: [] };
    items.forEach(function (r) {
      now.add(r.id);
      var o = old.get(r.id);
      if (!o) out.added.push(r);
      else if (P.canonical(o) === P.canonical(r)) out.unchanged.push(r);
      else out.changed.push({ before: o, after: r });
    });
    (oldItems || []).forEach(function (r) { if (!now.has(r.id)) out.removed.push(r); });
    return out;
  };
  /* likely duplicates among public records: same link, or the same company (or both market-wide in one stream) with the same
     or nearly the same headline (at least 80% of words shared) within 3 days */
  function wordSet(s) { return new Set(T.words(s)); }
  function similar(a, b) {
    var x = wordSet(a), y = wordSet(b);
    if (!x.size || !y.size) return false;
    var inter = 0; x.forEach(function (w) { if (y.has(w)) inter++; });
    return inter / (x.size + y.size - inter) >= 0.8;
  }
  P.possibleDuplicates = function (items) {
    var out = [];
    for (var i = 0; i < items.length; i++) for (var j = i + 1; j < items.length; j++) {
      var a = items[i], b = items[j], reason = null;
      if (DUP.normaliseUrl(a.url) === DUP.normaliseUrl(b.url)) reason = "same_link";
      else if (a.stream === b.stream && a.symbol === b.symbol && similar(a.headline, b.headline)) {
        var da = dayOf(a.published_at), db = dayOf(b.published_at);
        if (da !== null && db !== null && Math.abs(da - db) <= DUP.WINDOW_DAYS) reason = "similar_headline_within_3_days";
      }
      if (reason) out.push({ a: a, b: b, reason: reason });
      if (out.length >= 200) return out;
    }
    return out;
  };
  P.ageProblems = function (doc, now) {
    var t = Date.parse(doc.payload.exported_at), n = (now || new Date()).getTime();
    if (t > n + P.MAX_FUTURE_MINUTES * 60000) return ["exported_at: in the future (check this computer's clock)"];
    if (n - t > P.MAX_AGE_HOURS * 3600000) return ["stale: exported more than " + P.MAX_AGE_HOURS + " hours ago; the website would refuse it. Make a new export"];
    return [];
  };

  // ------------------------------------------------------------------------------------------------ signing key (inside the vault)
  /*
   * The ECDSA P-256 private key is created by WebCrypto and immediately wrapped (AES-256-GCM, WebCrypto wrapKey) with the vault's
   * data key. Only the wrapped bytes are kept, inside the encrypted vault; the private key's plain bytes never reach JavaScript.
   * While the vault is open the key is unwrapped as a non-extractable CryptoKey that can only sign. It is never exported, shown
   * or written anywhere else. The public key (SPKI) and its id are public.
   */
  var G = NA.signing = { FORMAT: "stocklens-news-signing-key", VERSION: 1, ALGORITHM: "ECDSA-P256-SHA256",
    KEYS: ["format", "version", "algorithm", "key_id", "public_key", "wrapped_private", "iv", "created_at", "last_sequence"],
    MAX_WRAPPED_B64: 400 };
  var EC = { name: "ECDSA", namedCurve: "P-256" }, SIGN = { name: "ECDSA", hash: "SHA-256" };
  function wrapAad(keyId, publicKey) { return utf8("stocklens-news signing key v1|" + keyId + "|" + publicKey); }
  G.checkRecord = function (r) {
    if (!exactKeys(r, G.KEYS) || r.format !== G.FORMAT || r.version !== G.VERSION || r.algorithm !== G.ALGORITHM ||
      typeof r.key_id !== "string" || !P.KEY_ID_RE.test(r.key_id) || typeof r.public_key !== "string" || r.public_key.length !== P.SPKI_B64_LEN || !B64_RE.test(r.public_key) ||
      typeof r.wrapped_private !== "string" || r.wrapped_private.length > G.MAX_WRAPPED_B64 || !B64_RE.test(r.wrapped_private) ||
      typeof r.iv !== "string" || !B64_RE.test(r.iv) || unb64(r.iv).length !== V.IV_BYTES || typeof r.created_at !== "string" || !STAMP_RE.test(r.created_at) ||
      !Number.isSafeInteger(r.last_sequence) || r.last_sequence < 0)
      throw new Error("the vault holds a damaged signing key record");
    return r;
  };
  async function selfTest(priv, publicKey) {
    var msg = rand(32), sig = await subtle.sign(SIGN, priv, msg);
    var pub = await subtle.importKey("spki", unb64(publicKey), EC, false, ["verify"]);
    if (!(await subtle.verify(SIGN, pub, sig, msg))) throw new Error("the signing key does not match its public key");
  }
  /* vault key -> {record (goes into state.signing), signer} */
  G.create = async function (vaultKey, now) {
    var pair = await subtle.generateKey(EC, true, ["sign", "verify"]);
    var spki = new Uint8Array(await subtle.exportKey("spki", pair.publicKey)), publicKey = b64(spki), keyId = await P.keyIdOf(spki), iv = rand(V.IV_BYTES);
    var wrapped = new Uint8Array(await subtle.wrapKey("pkcs8", pair.privateKey, vaultKey.dataKey, { name: "AES-GCM", iv: iv, additionalData: wrapAad(keyId, publicKey) }));
    pair = null;                                           // the extractable original is dropped; only the wrapped form is kept
    var record = { format: G.FORMAT, version: G.VERSION, algorithm: G.ALGORITHM, key_id: keyId, public_key: publicKey,
      wrapped_private: b64(wrapped), iv: b64(iv), created_at: DT.stamp(now), last_sequence: 0 };
    return { record: record, signer: await G.unlock(vaultKey, record) };
  };
  /* -> signer {privateKey: non-extractable CryptoKey (sign only), keyId, publicKey} */
  G.unlock = async function (vaultKey, record) {
    G.checkRecord(record);
    var priv;
    try {
      priv = await subtle.unwrapKey("pkcs8", unb64(record.wrapped_private), vaultKey.dataKey,
        { name: "AES-GCM", iv: unb64(record.iv), additionalData: wrapAad(record.key_id, record.public_key) }, EC, false, ["sign"]);
    } catch (e) { throw new Error("the signing key could not be unlocked (damaged record)"); }
    await selfTest(priv, record.public_key);
    if (await P.keyIdOf(unb64(record.public_key)) !== record.key_id) throw new Error("the signing key record is damaged (key id)");
    return { privateKey: priv, keyId: record.key_id, publicKey: record.public_key };
  };
  G.nextSequence = function (record, now) { return Math.max(record.last_sequence + 1, (now || new Date()).getTime()); };
  /* state + signer -> {text, doc}. Signs every item that is ready to publish (the whole snapshot) and advances the sequence. */
  G.exportPublication = async function (st, signer, now) {
    var rec = G.checkRecord(st.signing);
    if (rec.key_id !== signer.keyId) throw new Error("the unlocked signing key is not this vault's key");
    var items = P.sortItems(S.publicPreview(st));
    if (items.length > P.MAX_ITEMS) throw new Error("more than " + P.MAX_ITEMS + " items are ready; a publication holds at most " + P.MAX_ITEMS);
    var seq = G.nextSequence(rec, now);
    var payload = { audience: P.AUDIENCE, key_id: rec.key_id, sequence: seq, exported_at: DT.stamp(now), count: items.length, items: items };
    var bytes = utf8(P.canonical(payload));
    var sig = new Uint8Array(await subtle.sign(SIGN, signer.privateKey, bytes));
    var doc = { format: P.FORMAT, version: P.VERSION, payload: payload, payload_sha256: await NA.sha256Hex(bytes), signature: b64(sig), public_key: rec.public_key };
    var text = P.canonical(doc);
    var parsed = P.parse(text);
    if (parsed.problems.length) throw new Error("the export failed its own check: " + parsed.problems[0]);
    var vp = await P.verify(parsed.doc, rec.public_key);
    if (vp.length) throw new Error("the export failed its own check: " + vp[0]);
    rec.last_sequence = seq;
    event(st, null, "exported", "publication " + seq + ": " + items.length + " item" + (items.length === 1 ? "" : "s"), now);
    return { text: text, doc: doc };
  };
  /* the public half, as the website's future trust file (news_trust.json) */
  G.trustFile = function (record) {
    return JSON.stringify({ format: "stocklens-news-trust", version: 1, audience: P.AUDIENCE, key_id: record.key_id, public_key: record.public_key,
      minimum_sequence: 0, max_age_hours: P.MAX_AGE_HOURS }, null, 2) + "\n";
  };

  root.NA = NA;
  if (typeof module !== "undefined" && module.exports) module.exports = NA;
})(typeof globalThis !== "undefined" ? globalThis : this);
