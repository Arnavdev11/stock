// Generates the test fixtures in tests/fixtures/news_feed/ with the REAL Phase 1 code (shared/edition.js of the stocklens-news
// repository): its signEdition(), buildFeed() and canonical rules, and its own checkFeed() as the oracle for every feed written.
// Throwaway keys, fictional editions; nothing here is ever trusted in production.
//
//   node news_feed/dev/make_fixtures.mjs <path to the stocklens-news checkout>
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [phase1] = process.argv.slice(2);
if (!phase1) { console.error("usage: make_fixtures.mjs <stocklens-news checkout>"); process.exit(2); }
const E = await import(pathToFileURL(path.join(phase1, "shared", "edition.js")).href);
const OUT = path.join(path.dirname(new URL(import.meta.url).pathname), "..", "..", "tests", "fixtures", "news_feed");
const subtle = globalThis.crypto.subtle;
const NOW = Date.parse("2026-12-18T12:00:00+05:30");
const b64 = (u8) => Buffer.from(u8).toString("base64");

async function key() {
  const pair = await subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, false, ["sign", "verify"]);
  const spki = new Uint8Array(await subtle.exportKey("spki", pair.publicKey));
  return { priv: pair.privateKey, entry: { key_id: await E.keyIdOf(spki), public_key: b64(spki) } };
}
const A = await key(), B = await key();
const ITEMS = {
  "2026-12-16": [["order-wins", "TEST Alpha Fictional Rail Ltd \u2013 Wins \u20b9100 Cr order for 10 test coaches (fictional)."],
                 ["credit-ratings", "TEST Gamma Fictional Bank Ltd \u2013 Rating reaffirmed at TEST-AA (fictional)."]],
  "2026-12-17": [["acquisitions", "TEST Beta Fictional Power Ltd \u2013 Acquires 51% of a test solar firm (fictional)."],
                 ["mergers-jvs", "TEST Delta Fictional Ltd \u2013 Board approves test merger with \u0938\u0939\u093e\u092f\u0915 \u0915\u0902\u092a\u0928\u0940 (fictional) \ud83d\ude80."]],
  "2026-12-17-v2": [["acquisitions", "TEST Beta Fictional Power Ltd \u2013 Acquires 60% of a test solar firm (fictional, corrected)."]],
  "2026-12-18": [["fundraising", "TEST Epsilon Fictional Ltd \u2013 Raises \u20b950 Cr via a test QIP <b>not bold</b> & 'quoted' (fictional)."],
                 ["management-changes", "TEST Zeta Fictional Ltd \u2013 Appoints a test CFO (fictional)."],
                 ["order-wins", "TEST Eta Fictional Ltd \u2013 Bags a 50 MW test contract (fictional)."]],
};
async function edition(k, date, seq, items, action = "publish") {
  const payload = { action, audience: E.AUDIENCE, document_sha256: action === "publish" ? "ab".repeat(32) : null, edition_date: date, key_id: k.entry.key_id,
    items: items.map(([category, text], i) => ({ category, position: i + 1, text })), sequence: seq, signed_at: E.istStamp(NOW - 3600000) };
  const text = await E.signEdition(payload, k.priv);
  return { text, env: JSON.parse(text) };
}
const ed = {
  d16: await edition(A, "2026-12-16", 1000, ITEMS["2026-12-16"]),
  d17: await edition(A, "2026-12-17", 1100, ITEMS["2026-12-17"]),
  d17v2: await edition(A, "2026-12-17", 1200, ITEMS["2026-12-17-v2"]),
  d18: await edition(A, "2026-12-18", 1300, ITEMS["2026-12-18"]),
  d18wrongkey: await edition(B, "2026-12-18", 1300, ITEMS["2026-12-18"]),
  // validly SIGNED by the pinned key, but the text breaks the Phase 1 text rules (a right-to-left override)
  d18badtext: await edition(A, "2026-12-18", 1300, [["order-wins", "TEST Theta Fictional Ltd \u2013 Wins \u202eredro tset (fictional)."]]),
  // a validly signed WITHDRAWAL, planted in a feed index (a feed may only list published editions)
  w16: await edition(A, "2026-12-16", 1400, [], "withdraw"),
};
const row = (x) => ({ edition_date: x.env.payload.edition_date, sequence: x.env.payload.sequence, payload_sha256: x.env.payload_sha256 });
const FEEDS = {
  "feed1": { list: [ed.d16, ed.d17], last: 1100, version: 3 },                       // first publication
  "feed2": { list: [ed.d16, ed.d17v2, ed.d18], last: 1300, version: 5 },             // a correction of the 17th + the 18th
  "feed3": { list: [ed.d17v2, ed.d18], last: 1400, version: 6 },                     // the 16th withdrawn (sequence 1400)
  "feed-rollback": { list: [ed.d16, ed.d17], last: 1100, version: 3 },              // an older feed served again (rollback)
  "feed-old-correction": { list: [ed.d16, ed.d17, ed.d18], last: 1400, version: 7 }, // crafted index: the 17th back to the superseded edition
  "feed-wrongkey": { list: [ed.d16, ed.d18wrongkey], last: 1300, version: 4 },       // an edition signed by a key that is not pinned
  "feed-badtext": { list: [ed.d16, ed.d18badtext], last: 1300, version: 4 },         // signed, but forbidden text
  "feed-withdrawal-listed": { list: [ed.w16], last: 1400, version: 4, raw: true },    // crafted index listing a withdrawal
};
fs.rmSync(OUT, { recursive: true, force: true });
const oracle = {};
const trustedA = await E.importTrustedKeys([A.entry]);
for (const [name, f] of Object.entries(FEEDS)) {
  const dir = path.join(OUT, name);
  fs.mkdirSync(path.join(dir, "v1", "editions"), { recursive: true });
  const index = E.buildFeed(f.raw ? [] : f.list.map(row), NOW, { last_sequence: f.last, feed_version: f.version });
  if (f.raw) index.editions = f.list.map((x) => ({ edition_date: x.env.payload.edition_date, path: E.editionPath(x.env.payload_sha256), payload_sha256: x.env.payload_sha256, sequence: x.env.payload.sequence }));
  fs.writeFileSync(path.join(dir, E.FEED_PATH), JSON.stringify(index));
  for (const x of f.list) fs.writeFileSync(path.join(dir, E.editionPath(x.env.payload_sha256)), x.text);
  const r = await E.checkFeed(JSON.stringify(index), async (p) => { try { return fs.readFileSync(path.join(dir, p), "utf8"); } catch (e) { return null; } }, trustedA);
  oracle[name] = { phase1_checkFeed_ok: r.problems.length === 0, problems: r.problems };
}
const trust = (keys) => JSON.stringify({ format: "stocklens-news-feed-trust", version: 1, audience: E.AUDIENCE, feed_url: "https://stocklens-news-feed-test.pages.dev",
  keys, min_sequence: 1, min_feed_version: 1 }, null, 2) + "\n";
fs.writeFileSync(path.join(OUT, "trust-test-key-A.json"), trust([A.entry]));
fs.writeFileSync(path.join(OUT, "trust-test-key-B.json"), trust([B.entry]));
// Phase 1 textProblems() on a corpus: the website's text_problems() must agree on every entry
const CORPUS = ["Plain text.", "\u20b9100 Cr \u0930\u093f\u0932\u093e\u092f\u0902\u0938 \ud83d\ude80 % & <b>", " leading", "trailing ", "\u00a0nbsp edge", "tab\tinside", "line\nbreak",
  "cr\rinside", "\u2028sep", "x\u2029", "bidi \u202e override", "isolate \u2066x\u2069", "bom \ufeff", "c1 \u0085 control", "del \u007f", "zero\u200dwidth joiner ok",
  "ideographic\u3000space inside", "\u3000edge", "a".repeat(1000), "a".repeat(1001), "\ud83d\ude80".repeat(1000), "\ud83d\ude80".repeat(1001), "", "x\u200b", "\u180e mongolian"];
const texts = CORPUS.map((t) => ({ text: t, phase1_problems: E.textProblems(t).length }));
fs.writeFileSync(path.join(OUT, "oracle.json"), JSON.stringify({ now: "2026-12-18T12:00:00+05:30", generated_by: "Phase 1 shared/edition.js (signEdition, buildFeed, checkFeed, textProblems)",
  note: "THROWAWAY TEST KEYS - never trust these anywhere", feeds: oracle, texts }, null, 2) + "\n");
console.log(JSON.stringify(oracle));
