// Run: node tests/test_books.js   (no network, no browser). Static checks of the Books section: the configuration, the page, the navigation link, the publishing step and the limits.
const fs = require("fs"), crypto = require("crypto"), assert = require("assert");
const ROOT = __dirname + "/..";
let checks = 0;
const ok = (c, m) => { checks++; assert.ok(c, m); }, eq = (a, b, m) => { checks++; assert.deepStrictEqual(a, b, m); }, re = (s, r, m) => { checks++; assert.match(s, r, m); }, no = (s, r, m) => { checks++; assert.doesNotMatch(s, r, m); };
const rd = (p) => fs.readFileSync(ROOT + "/" + p, "utf8");
const page = rd("books/index.html"), js = rd("books/books.js"), css = rd("books/books.css"), cfgSrc = rd("books/books-config.js"), home = rd("index.html");
global.window = {}; eval(cfgSrc); const B = window.STOCKLENS_BOOKS;

// 1. configuration
ok(Array.isArray(B) && B.length === 2, "the Hindi book plus the prepared English Edition draft (no fictional books)");
const PUB = B.filter((x) => x.publicationStatus === "published");
eq(PUB.length, 1, "exactly one published book");
const b = PUB[0];
// 1a. English Edition: prepared but hidden, with no unconfirmed details
const en = B.find((x) => x.id === "paise-ki-samajh-english");
ok(en, "English Edition entry is prepared");
eq([en.publicationStatus, en.availabilityStatus, en.language, en.languageCode, en.author, en.translationOf], ["draft", "not-available", "English", "en", "Dev Chandrakar", "paise-ki-samajh"], "English Edition is a hidden draft of the Hindi book");
eq(en.structure, { parts: 11, chapters: 56, appendices: 15 }, "English Edition has the same structure");
eq([en.title, en.subtitle, en.description, en.cover, en.price, en.payhipUrl, en.sampleUrl, en.amazonKindleUrl, en.paperbackUrl], ["", "", "", "", "", "", "", "", ""], "English title, cover, price and links stay empty until the author confirms them");
re(js, /publicationStatus==="published"/, "the page shows only published books");
{ // run the page script against a stub DOM: the draft must not be drawn
  const made = [], stub = () => ({ appendChild(c) { made.push(c); return c; }, setAttribute() {}, removeAttribute() {}, addEventListener() {}, querySelectorAll: () => [], querySelector: () => ({ setAttribute() {} }), set textContent(v) {}, hidden: false });
  const doc = { getElementById: stub, createElement: stub, addEventListener() {} };
  const w = { STOCKLENS_BOOKS: B };
  new Function("window", "document", js)(w, doc);
  eq(w.SLBooks.BOOKS.map((x) => x.id), ["paise-ki-samajh"], "the English draft is not drawn on the page");
}
for (const k of ["id","title","subtitle","author","language","category","cover","description","price","currency","payhipUrl","amazonKindleUrl","paperbackUrl","sampleUrl","officialSiteUrl","publicationStatus","availabilityStatus"]) ok(k in b, "config field: " + k);
eq([b.title, b.subtitle, b.author, b.language, b.category, b.format], ["पैसे की समझ, अमीरी की राह", "कमाई, बचत और निवेश से बेहतर भविष्य की ओर", "Dev Chandrakar", "Hindi", "Personal Finance and Investment Education", "Digital eBook"], "book details as approved");
eq([b.price, b.currency], [199, "INR"], "Payhip price Rs 199");
eq(b.structure, { parts: 11, chapters: 56, appendices: 15 }, "11 parts, 56 chapters, 15 appendices");
eq(b.payhipUrl, "https://payhip.com/b/IT3sJ", "the verified Payhip product URL"); re(b.sampleUrl, /^https:\/\/payhip\.com\/preview\/IT3sJ$/, "sample = the Payhip preview of the same product");
eq([b.amazonKindleUrl, b.paperbackUrl], ["", ""], "no Amazon or paperback link until they exist (no invented links)");
eq(b.officialSiteUrl, "https://devstockmarket-academy.pages.dev/", "the official book website (verified live by the owner and opened in a browser)");
eq(b.topics.length, 13, "the thirteen requested topics");
no(JSON.stringify(b), /\b(rating|ratings|review|reviews|testimonial|bestseller|sold|copies)\b/i, "no invented rating, review or sales claim");
// 2. cover
const cover = fs.readFileSync(ROOT + "/books/img/paise-ki-samajh-cover.jpg");
eq(crypto.createHash("sha256").update(cover).digest("hex"), "b3b746e5b025581049f6237fd305ee7ae72dba0763139026b047a214b074f2f0", "the cover is the approved cover, byte for byte");
eq([cover[0], cover[1]], [0xFF, 0xD8], "a real JPEG");
// 3. page: SEO and semantics
re(page, /<title>Financial Education Books in Hindi \| StockLens<\/title>/, "title"); re(page, /<meta name="description" content="Explore Hindi financial education books covering personal finance, saving, mutual funds, stock market fundamentals and investment education\.">/, "meta description");
re(page, /<link rel="canonical" href="https:\/\/getstocklens\.in\/books\/">/, "canonical"); for (const p of ["og:title", "og:description", "og:url", "og:image", "og:type"]) re(page, new RegExp('property="' + p + '"'), p);
re(page, /<h1>StockLens Book Store<\/h1>/, "heading"); re(page, /Learn Finance\. Understand Markets\. Build Financial Knowledge\./, "supporting headline"); re(page, /<main\b/, "semantic main");
const ld = JSON.parse(page.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/)[1]);
eq([ld["@type"], ld.name, ld.author.name, ld.inLanguage, ld.offers.price, ld.offers.priceCurrency, ld.offers.url], ["Book", b.title, b.author, "hi", "199", "INR", b.payhipUrl], "structured data matches the configuration");
no(JSON.stringify(ld), /aggregateRating|review|amazon/i, "no rating, review or Amazon data in the structured data");
re(page, /The books listed on StockLens are intended for educational and informational purposes only\. They do not constitute personalized investment advice, stock recommendations or guarantees of financial returns\./, "required disclaimer, word for word");
re(page, /authored by Dev Chandrakar and is being promoted through StockLens/, "author disclosure");
// 4. page: no payment collection, no tracking, no new dependencies
no(page + js, /<form[^>]*method="post"|type="(password|tel)"|credit.?card|card.?number|cvv|<iframe|gtag|analytics|pixel|fbq/i, "no payment or personal-data fields, no tracking");
no(js, /\bfetch\(|XMLHttpRequest|localStorage|sessionStorage|document\.cookie|eval\(|innerHTML|document\.write/, "the page script fetches nothing, stores nothing and never writes raw HTML");
eq((page.match(/<script src=/g) || []).length, 2, "two local scripts only"); no(page, /<script src="https?:/, "no third-party script"); eq((page.match(/rel="stylesheet"/g) || []).length, 2, "the font (same as the main page) and the local stylesheet");
// 5. buttons
for (const t of ["Buy eBook – ", "Buy on Amazon Kindle", "Read Free Sample", "View Book Details", "Visit Official Book Website"]) ok(js.includes(t), "button text: " + t);
re(js, /safeUrl/, "links are used only when they are https addresses; an empty link becomes a disabled button");
// 6. navigation on the main page: Books after Compare, and nothing else in the bar changed
const i1 = home.indexOf('data-gb-compare="1">Compare</a></li>'), i2 = home.indexOf('data-gb-books="1"');
ok(i1 > 0 && i2 > i1 && i2 - i1 < 80, "Books comes immediately after Compare (and before the search field, which sits after the list)");
re(home, /<a href="books\/" data-gb-books="1">/, "Books links to the books/ page"); eq((home.match(/data-gb-books/g) || []).length, 1, "one Books link in the bar");
for (const l of ["Overview", "Fundamentals", "Financials", "Shareholding", "Technical", "Research"]) ok(home.includes('{key:"' + l.toLowerCase() + '",label:"' + l + '"'), "existing tab kept: " + l);
const barOrder = page.slice(page.indexOf('<nav class="gb-sections"'), page.indexOf('</nav>'));
eq([...barOrder.matchAll(/<li><a [^>]*>(?:<svg[\s\S]*?<\/svg>)?([A-Za-z]+)<\/a>/g)].map((m) => m[1]), ["Overview", "Fundamentals", "Financials", "Shareholding", "Technical", "Research", "Compare", "Books"], "the Books page shows the same order, then the search");
ok(page.indexOf("</nav>") < page.indexOf('id="bkSearchForm"'), "search comes after Books"); re(barOrder, /<a href="\.\/" aria-current="true">/, "Books is marked current on its own page");
// 7. publishing: both site-building workflows copy the books folder; nothing else in them changed
for (const w of ["update.yml", "market_data.yml"]) { const y = rd(".github/workflows/" + w); eq((y.match(/cp -r books _site\/books; fi/g) || []).length, 1, w + " copies the books folder once"); ok(y.indexOf("cp index.html _site/") < y.indexOf("cp -r books _site/books") && y.indexOf("cp -r books _site/books") < y.indexOf("sensex_publish.py guard"), w + ": the copy sits before the publication guard"); }
console.log("Books tests passed (" + checks + " checks)");
