// Builds signed publication fixtures with the News Admin's own WebCrypto code, for the Python website-side tests
// (test_news_publication.py). Usage: node tests/news_publication_fixtures.js <out-dir>
"use strict";
const fs = require("fs"), path = require("path");
globalThis.NA = require(path.join(__dirname, "..", "news_admin_web", "src", "core.js"));
const NA = globalThis.NA, P = NA.publication, G = NA.signing;
const out = process.argv[2];
const enc = (s) => new TextEncoder().encode(s);
const rec = (i, extra) => Object.assign({ schema_version: 1, id: "n_" + String(i).padStart(20, "0"), stream: "corporate_announcements",
  headline: "Company " + i + " receives an order", summary: "The company said it received an order from a domestic utility, as disclosed to the exchange.",
  categories: ["Orders and Contracts"], company: "LARSEN & TOUBRO LTD.", symbol: "LT", source_name: "NSE", source_type: "exchange_filing",
  url: "https://nsearchives.nseindia.com/corporate/LT_" + i + ".pdf", published_at: "2026-12-11T17:05:40+05:30", approved_at: "2026-12-12T10:15:00+05:30" }, extra || {});
async function sign(signer, publicKey, keyId, seq, exportedAt, items) {
  const payload = { audience: P.AUDIENCE, key_id: keyId, sequence: seq, exported_at: exportedAt, count: items.length, items };
  const bytes = enc(P.canonical(payload));
  const sig = new Uint8Array(await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, signer.privateKey, bytes));
  return { format: P.FORMAT, version: 1, payload, payload_sha256: await NA.sha256Hex(bytes), signature: NA.vault._b64(sig), public_key: publicKey };
}
(async () => {
  fs.mkdirSync(out, { recursive: true });
  const key = await NA.vault.createKey("correct horse battery 42"), key2 = await NA.vault.createKey("correct horse battery 42");
  const a = await G.create(key), b = await G.create(key2);
  const A = (seq, at, items) => sign(a.signer, a.record.public_key, a.record.key_id, seq, at, items);
  const files = {
    trust: G.trustFile(a.record), trust_other: G.trustFile(b.record),
    p100: P.canonical(await A(100, "2026-12-12T10:00:00+05:30", [rec(1), rec(2)])),
    p200: P.canonical(await A(200, "2026-12-12T12:00:00+05:30", [rec(1), rec(2), rec(3)])),
    p200_other: P.canonical(await A(200, "2026-12-12T12:30:00+05:30", [rec(1)])),
    p300_stale: P.canonical(await A(300, "2026-12-01T12:00:00+05:30", [rec(4)])),
    p400_future: P.canonical(await A(400, "2026-12-12T14:00:00+05:30", [rec(5)])),
    p500_empty: P.canonical(await A(500, "2026-12-12T12:45:00+05:30", [])),
    p600_private: P.canonical(await A(600, "2026-12-12T12:50:00+05:30", [rec(6, { note: "PRIVATE" })])),
    p700_dupe: P.canonical(await A(700, "2026-12-12T12:50:00+05:30", [rec(7), rec(7)])),
    p800_unicode: P.canonical(await A(800, "2026-12-12T12:55:00+05:30", [rec(8, { summary: "Order worth ₹1,200 crore — naïve “quotes” test, as disclosed to the exchange.", headline: "Ünïcode héadline ok" })])),
    p900_otherkey: P.canonical(await sign(b.signer, b.record.public_key, b.record.key_id, 900, "2026-12-12T12:55:00+05:30", [rec(9)])),
    p950_bool: P.canonical(await A(950, "2026-12-12T12:55:00+05:30", [rec(10, { schema_version: true })])),
    canonical_cases: JSON.stringify([{ b: 1, a: [true, false, null, -5, 0], "é": "\u0000\u0001\b\t\n\f\r\u001f\u007f\"\\/  😀", c: { z: {}, y: [] } }].map((v) => [v, P.canonical(v)]))
  };
  for (const [k, v] of Object.entries(files)) fs.writeFileSync(path.join(out, k + ".json"), v);
  console.log(JSON.stringify({ key_id: a.record.key_id }));
})().catch((e) => { console.error(e); process.exit(1); });
