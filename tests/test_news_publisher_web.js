// Offline tests of signed exports (News Admin) and of the GitHub Publisher logic, with a fake GitHub API. No network is used.
//   Run: node tests/test_news_publisher_web.js
//   NA_HTML=<News Admin page> and/or NP_HTML=<Publisher page>: run the same tests against the code inside BUILT pages.
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs"), path = require("path"), vm = require("vm");

const ROOT = path.join(__dirname, "..");
const WEB = path.join(ROOT, "news_admin_web"), PUBWEB = path.join(ROOT, "news_publisher_web");
function loadPages() {
  if (process.env.NP_HTML) {
    const page = fs.readFileSync(process.env.NP_HTML, "utf8");
    const scripts = [...page.matchAll(/<script>([\s\S]*?)<\/script>/g)];
    assert.equal(scripts.length, 1);
    const noop = () => {};
    globalThis.document = { addEventListener: noop, getElementById: () => null, body: { classList: { add: noop, remove: noop } } };
    globalThis.window = globalThis;
    if (typeof globalThis.addEventListener !== "function") globalThis.addEventListener = noop;
    delete globalThis.NA; delete globalThis.NP;
    vm.runInThisContext(scripts[0][1], { filename: path.basename(process.env.NP_HTML) });
    return { NA: globalThis.NA, NP: globalThis.NP };
  }
  const NA = require("./news_admin_web_load.js")();
  globalThis.NA = NA;
  return { NA, NP: require(path.join(PUBWEB, "src", "publisher.js")) };
}
const { NA, NP } = loadPages();
const P = NA.publication, G = NA.signing;
const DIRECTORY = JSON.parse(fs.readFileSync(path.join(ROOT, "tests", "fixtures", "news_admin", "stock_directory_sample.json"), "utf8"));
const NOW = new Date("2026-12-12T13:00:00+05:30");
const PW = "correct horse battery 42";
const TOKEN = "github_pat_11AAAAAAA0abcdefghijkl_" + "x".repeat(59);
const enc = (s) => new TextEncoder().encode(s);
const later = (min) => new Date(NOW.getTime() + min * 60000);

async function readyVault(n) {
  const key = await NA.vault.createKey(PW);
  const st = NA.state.empty(); st.directory = DIRECTORY;
  const r = NA.feeds.parse(fs.readFileSync(path.join(WEB, "samples", "nse_announcements_page.html")), "NSE");
  const { added } = await NA.state.addDrafts(st, r.records, NOW);
  const sums = ["Hindustan Aeronautics said it received an order from the Ministry of Defence, per its filing.",
    "ITC said its board approved an interim dividend; the record date is in the filing."];
  for (let i = 0; i < (n === undefined ? 2 : n); i++) {
    await NA.state.edit(st, added[i].id, { summary: sums[i], note: "PRIVATE-NOTE-" + i }, NOW);
    NA.state.approve(st, added[i].id, true, "PRIVATE-REVIEW-" + i, NOW);
  }
  const made = await G.create(key, NOW);
  st.signing = made.record;
  return { key, st, signer: made.signer, added };
}
/* sign any payload with a real signer (to build hostile but validly signed files) */
async function signRaw(signer, payload, publicKey) {
  const bytes = enc(P.canonical(payload));
  const sig = new Uint8Array(await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, signer.privateKey, bytes));
  return { format: P.FORMAT, version: 1, payload, payload_sha256: await NA.sha256Hex(bytes), signature: NA.vault._b64(sig), public_key: publicKey };
}

// ================================================================================================ signing key in the vault
test("the signing key: wrapped inside the vault, non-extractable and sign-only while open, survives seal/open, never exported", async () => {
  const { key, st, signer } = await readyVault(0);
  assert.equal(signer.privateKey.extractable, false);
  assert.deepEqual(signer.privateKey.usages, ["sign"]);
  assert.equal(signer.privateKey.type, "private");
  assert.match(st.signing.key_id, /^k_[0-9a-f]{16}$/);
  assert.deepEqual(Object.keys(st.signing).sort(), G.KEYS.slice().sort());
  const sealed = await NA.vault.seal(key, st, NOW);
  assert.ok(!sealed.includes(st.signing.wrapped_private) && !sealed.includes(st.signing.public_key), "the vault file holds only ciphertext");
  const re = await NA.vault.open(sealed, PW);
  const s2 = await G.unlock(re.key, re.state.signing);
  assert.equal(s2.keyId, st.signing.key_id);
  assert.equal(s2.privateKey.extractable, false);
  await assert.rejects(crypto.subtle.exportKey("pkcs8", s2.privateKey));
  await assert.rejects(crypto.subtle.exportKey("jwk", s2.privateKey));
  const out = await G.exportPublication(re.state, s2, NOW);
  for (const secret of [st.signing.wrapped_private, st.signing.iv, "wrapped_private", "PRIVATE"]) assert.ok(!out.text.includes(secret), secret);
  assert.ok(!G.trustFile(st.signing).includes(st.signing.wrapped_private));
  assert.deepEqual(Object.keys(JSON.parse(G.trustFile(st.signing))).sort(), ["audience", "format", "key_id", "max_age_hours", "minimum_sequence", "public_key", "version"]);
});

test("the signing key cannot be unwrapped with another vault's key, and a damaged record is refused", async () => {
  const a = await readyVault(0), other = await NA.vault.createKey(PW);
  await assert.rejects(G.unlock(other, a.st.signing), /could not be unlocked/);
  const b = await readyVault(0);
  await assert.rejects(G.unlock(a.key, Object.assign({}, a.st.signing, { public_key: b.st.signing.public_key })), /could not be unlocked|does not match/);
  await assert.rejects(G.unlock(a.key, Object.assign({}, a.st.signing, { key_id: b.st.signing.key_id })), /could not be unlocked|damaged/);
  const w = NA.vault._unb64(a.st.signing.wrapped_private); w[10] ^= 1;
  await assert.rejects(G.unlock(a.key, Object.assign({}, a.st.signing, { wrapped_private: NA.vault._b64(w) })), /could not be unlocked/);
  for (const bad of [{ extra: 1 }, { last_sequence: -1 }, { last_sequence: 1.5 }, { algorithm: "RSA" }, { iv: "AAAA" }, { wrapped_private: "x".repeat(500) }])
    assert.throws(() => G.checkRecord(Object.assign({}, a.st.signing, bad)), /damaged signing key/);
  // a vault holding a damaged record does not open
  const st = Object.assign({}, a.st, { signing: Object.assign({}, a.st.signing, { version: 2 }) });
  await assert.rejects(NA.vault.open(await NA.vault.seal(a.key, st, NOW), PW), /damaged signing key/);
});

test("the sequence only goes up: a reopened older vault and a clock set back still give a higher number", async () => {
  const { key, st, signer } = await readyVault(1);
  const old = await NA.vault.seal(key, st, NOW);
  const e1 = await G.exportPublication(st, signer, NOW);
  const e2 = await G.exportPublication(st, signer, new Date(NOW.getTime() - 86400000));       // clock set back a day
  assert.ok(e2.doc.payload.sequence === e1.doc.payload.sequence + 1);
  const re = await NA.vault.open(old, PW);                                                     // older vault (last_sequence 0)
  const e3 = await G.exportPublication(re.state, await G.unlock(re.key, re.state.signing), later(1));
  assert.ok(e3.doc.payload.sequence > e1.doc.payload.sequence, "time-based sequence keeps rising");
  assert.equal(e1.doc.payload.sequence, NOW.getTime());
  assert.ok(st.events.some((e) => e.action === "exported"));
});

test("an export holds only publishable items, public fields only; pending, rejected, rights-blocked and unticked items never appear", async () => {
  const { st, signer, added } = await readyVault(2);
  NA.state.reject(st, added[2].id, "PRIVATE-REASON", NOW);
  const out = await G.exportPublication(st, signer, NOW);
  assert.equal(out.doc.payload.count, 2);
  assert.deepEqual(out.doc.payload.items.map((r) => Object.keys(r)), [NA.items.PUBLIC_FIELDS, NA.items.PUBLIC_FIELDS]);
  for (const s of ["PRIVATE-NOTE", "PRIVATE-REVIEW", "PRIVATE-REASON", "source_text", "rights", "Ministry of Defence ("]) assert.ok(!out.text.includes(s), s);
  const ids = out.doc.payload.items.map((r) => r.id);
  for (const it of st.items) if (it.state !== "approved") assert.ok(!ids.includes(it.id), it.state);
  NA.state.unapprove(st, added[0].id, NOW);
  const out2 = await G.exportPublication(st, signer, later(1));
  assert.equal(out2.doc.payload.count, 1, "an item moved back to pending leaves the next snapshot");
  assert.equal(P.parse(out.text).problems.length, 0);
  assert.deepEqual(await P.verify(P.parse(out.text).doc, st.signing.public_key), []);
});

// ================================================================================================ the publication file
test("strict file checks: only the exact signed bytes; re-formatting, duplicate keys, extra or private fields are refused", async () => {
  const { st, signer } = await readyVault(2);
  const { text, doc } = await G.exportPublication(st, signer, NOW);
  assert.deepEqual(P.parse(text).problems, []);
  const cases = {
    pretty: JSON.stringify(doc, null, 2),
    trailing_newline: text + "\n",
    duplicate_key: text.replace('{"format":', '{"format":"x","format":'),
    reordered: JSON.stringify(Object.assign({ version: 1 }, doc)),
    not_json: text.slice(0, -1),
    extra_top: P.canonical(Object.assign({}, doc, { note: "x" })),
    extra_payload: P.canonical(Object.assign({}, doc, { payload: Object.assign({}, doc.payload, { note: "x" }) })),
    count: P.canonical(Object.assign({}, doc, { payload: Object.assign({}, doc.payload, { count: 3 }) })),
    sequence_zero: P.canonical(Object.assign({}, doc, { payload: Object.assign({}, doc.payload, { sequence: 0 }) })),
    sequence_text: P.canonical(Object.assign({}, doc, { payload: Object.assign({}, doc.payload, { sequence: "5" }) })),
    audience: P.canonical(Object.assign({}, doc, { payload: Object.assign({}, doc.payload, { audience: "example.com" }) })),
    format: P.canonical(Object.assign({}, doc, { format: "other" })),
    float: text.replace('"version":1', '"version":1.0'),
    big: '"' + "x".repeat(P.MAX_BYTES) + '"'
  };
  for (const [name, t] of Object.entries(cases)) assert.ok(P.parse(t).problems.length, name);
  for (const k of NA.items.PRIVATE_ONLY.concat(["unknown_field"])) {
    const items = doc.payload.items.map((r, i) => i ? r : Object.assign({}, r, { [k]: "secret" }));
    const forged = await signRaw(signer, Object.assign({}, doc.payload, { items }), st.signing.public_key);
    const res = P.parse(P.canonical(forged));
    assert.ok(res.problems.some((p) => /private_or_unknown_fields/.test(p)), k);
  }
  const dupe = await signRaw(signer, Object.assign({}, doc.payload, { items: [doc.payload.items[0], doc.payload.items[0]], count: 2 }), st.signing.public_key);
  assert.ok(P.parse(P.canonical(dupe)).problems.some((p) => /repeated id/.test(p)));
  const html = await signRaw(signer, Object.assign({}, doc.payload, { items: [Object.assign({}, doc.payload.items[0], { headline: "<script>alert(1)</script>" })], count: 1 }), st.signing.public_key);
  assert.ok(P.parse(P.canonical(html)).problems.length);
  const jsurl = await signRaw(signer, Object.assign({}, doc.payload, { items: [Object.assign({}, doc.payload.items[0], { url: "javascript:alert(1)" })], count: 1 }), st.signing.public_key);
  assert.ok(P.parse(P.canonical(jsurl)).problems.length);
});

test("signature checks: changed items, recomputed hash, another key, a pinned key and a wrong key id are all refused", async () => {
  const a = await readyVault(2), b = await readyVault(0);
  const { doc } = await G.exportPublication(a.st, a.signer, NOW);
  const items = doc.payload.items.map((r, i) => i ? r : Object.assign({}, r, { headline: "A different headline" }));
  const changed = Object.assign({}, doc, { payload: Object.assign({}, doc.payload, { items }) });
  assert.match((await P.verify(changed))[0], /changed after signing/);
  changed.payload_sha256 = await NA.sha256Hex(enc(P.canonical(changed.payload)));
  assert.match((await P.verify(changed))[0], /signature/);
  const otherKey = Object.assign({}, doc, { public_key: b.st.signing.public_key });
  assert.match((await P.verify(otherKey))[0], /key_id/);
  const resigned = await signRaw(b.signer, Object.assign({}, doc.payload, { key_id: b.st.signing.key_id }), b.st.signing.public_key);
  assert.deepEqual(await P.verify(resigned), [], "a different key verifies on its own");
  assert.match((await P.verify(resigned, a.st.signing.public_key))[0], /not the expected signing key/);
  const sig = NA.vault._unb64(doc.signature); sig[5] ^= 1;
  assert.match((await P.verify(Object.assign({}, doc, { signature: NA.vault._b64(sig) })))[0], /signature/);
  assert.match((await P.verify(Object.assign({}, doc, { public_key: "A".repeat(122) + "==" })))[0], /P-256/);
});

test("age: the Publisher refuses an export over 96 hours old or from the future", async () => {
  const { st, signer } = await readyVault(1);
  const { text } = await G.exportPublication(st, signer, NOW);
  assert.ok((await NP.loadExport(text, later(60))).doc);
  assert.match((await NP.loadExport(text, later(96 * 60 + 1))).problems[0], /stale/);
  assert.match((await NP.loadExport(text, later(-11))).problems[0], /future/);
});

test("possible duplicates: same link, or same company and nearly the same headline within 3 days", async () => {
  const { st, signer } = await readyVault(1);
  const { doc } = await G.exportPublication(st, signer, NOW);
  const r = doc.payload.items[0];
  const twin = Object.assign({}, r, { id: "n_00000000000000000001", url: "https://www.nseindia.com/other-link", headline: r.headline.toUpperCase() + "!" });
  const far = Object.assign({}, twin, { id: "n_00000000000000000002", published_at: "2026-11-01" });
  const sameLink = Object.assign({}, r, { id: "n_00000000000000000003", headline: "Something else entirely different here" });
  const d = P.possibleDuplicates([r, twin, far, sameLink]);
  const pairs = d.map((x) => [x.a.id, x.b.id, x.reason]);
  assert.ok(pairs.some((p) => p[1] === twin.id && p[2] === "similar_headline_within_3_days"));
  assert.ok(pairs.some((p) => p[1] === sameLink.id && p[2] === "same_link"));
  assert.ok(!pairs.some((p) => p.includes(far.id) && p[0] === r.id && p[2] !== "same_link"));
});

// ================================================================================================ fake GitHub
class FakeGitHub {
  constructor(opts) {
    this.repo = Object.assign({ full_name: "Arnavdev11/stocklens-news", private: true, archived: false, permissions: { push: true } }, opts && opts.repo);
    this.branch = true; this.file = null; this.commits = 0; this.calls = []; this.next = []; this.token = TOKEN;
  }
  respond(status, body, headers) {
    const h = Object.assign({ "content-type": "application/json" }, headers || {});
    return { status, headers: { get: (k) => (k.toLowerCase() in h ? String(h[k.toLowerCase()]) : null) }, text: async () => (typeof body === "string" ? body : JSON.stringify(body)) };
  }
  sha(t) { return require("crypto").createHash("sha1").update(t).digest("hex"); }
  fetch = async (url, o) => {
    this.calls.push({ url, o });
    const u = new URL(url);
    if (u.origin !== "https://api.github.com") throw new Error("blocked host " + u.origin);
    const forced = this.next.shift();
    if (forced) { if (forced === "network") throw new TypeError("Failed to fetch"); if (forced === "hang") return new Promise(() => {}); return this.respond(...forced); }
    if (o.headers.Authorization !== "Bearer " + this.token) return this.respond(401, { message: "Bad credentials" });
    const p = u.pathname, base = "/repos/Arnavdev11/stocklens-news";
    if (o.method === "GET" && p === base) return this.respond(200, this.repo);
    if (o.method === "GET" && p === base + "/branches/main") return this.branch ? this.respond(200, { name: "main" }) : this.respond(404, { message: "Branch not found" });
    if (p === base + "/contents/news/approved_news.json") {
      if (o.method === "GET") {
        if (!this.file) return this.respond(404, { message: "Not Found" });
        if (o.headers.Accept === "application/vnd.github.raw+json") return this.respond(200, this.file.text);
        const big = Buffer.byteLength(this.file.text) > 1024 * 1024;
        return this.respond(200, { type: "file", path: "news/approved_news.json", sha: this.file.sha, size: Buffer.byteLength(this.file.text), encoding: big ? "none" : "base64",
          content: big ? "" : Buffer.from(this.file.text, "utf8").toString("base64").replace(/(.{60})/g, "$1\n") });
      }
      if (o.method === "PUT") {
        const b = JSON.parse(o.body);
        if ((this.file && b.sha !== this.file.sha) || (!this.file && b.sha)) return this.respond(409, { message: "does not match" });
        if (!this.repo.permissions.push) return this.respond(403, { message: "Resource not accessible by personal access token" });
        const text = Buffer.from(b.content, "base64").toString("utf8");
        this.file = { text, sha: this.sha(text + this.commits) }; this.commits++;
        const c = this.sha("commit" + this.commits);
        return this.respond(this.commits === 1 ? 201 : 200, { content: { path: "news/approved_news.json", sha: this.file.sha }, commit: { sha: c, html_url: "https://github.com/Arnavdev11/stocklens-news/commit/" + c } });
      }
    }
    return this.respond(404, { message: "Not Found" });
  };
}
const clientFor = (gh, tok) => NP.client(gh.fetch, () => (tok === undefined ? TOKEN : tok));
async function connect(gh, doc) { const c = clientFor(gh); await NP.checkTarget(c); const remote = await NP.readRemote(c, doc.public_key); return { c, remote, plan: NP.plan(doc, remote) }; }
const allTicks = (plan) => Object.fromEntries(plan.needs.map((n) => [n.id, true]));

test("tokens: only fine-grained github_pat_ tokens; classic, app, empty, spaced and malformed tokens are refused before any request", async () => {
  assert.equal(NP.tokenProblem(TOKEN), null);
  for (const t of ["", null, "ghp_" + "a".repeat(36), "gho_" + "a".repeat(36), "ghs_abc", "github_pat_short", "github_pat_" + "a".repeat(30) + " x", "Bearer " + TOKEN, TOKEN + "\n"])
    assert.ok(NP.tokenProblem(t), String(t));
  const gh = new FakeGitHub();
  await assert.rejects(clientFor(gh, "ghp_" + "a".repeat(36)).call("repo"), (e) => e.kind === "auth");
  assert.equal(gh.calls.length, 0, "nothing was sent");
});

test("authentication: a valid token connects; a wrong or expired token gives a clear 401 message", async () => {
  const gh = new FakeGitHub();
  assert.deepEqual(await NP.checkTarget(clientFor(gh)), { full_name: "Arnavdev11/stocklens-news", private: true });
  const bad = "github_pat_" + "Z".repeat(82);
  await assert.rejects(NP.checkTarget(clientFor(gh, bad)), (e) => e.kind === "auth" && /wrong, expired or revoked/.test(e.message));
});

test("only the fixed target: exact allowed calls, api.github.com only, the token only in the Authorization header", async () => {
  const gh = new FakeGitHub(), c = clientFor(gh);
  for (const name of ["contents", "../repos/Arnavdev11/stock", "constructor", "__proto__", "toString"]) await assert.rejects(c.call(name), /not an allowed GitHub call/);
  const { st, signer } = await readyVault(2);
  const { text, doc } = await G.exportPublication(st, signer, NOW);
  const k = await connect(gh, doc);
  await NP.publish(k.c, text, doc, k.plan, allTicks(k.plan));
  const allowed = Object.values(NP.ROUTES).map((r) => r.method + " https://api.github.com" + r.path);
  for (const call of gh.calls) {
    assert.ok(allowed.includes(call.o.method + " " + call.url), call.o.method + " " + call.url);
    assert.ok(!/Arnavdev11\/stock(\/|$|\?)/.test(call.url), "never Arnavdev11/stock");
    assert.ok(!call.url.includes(TOKEN) && !(call.o.body || "").includes(TOKEN), "the token is never in a URL or body");
    assert.equal(call.o.headers.Authorization, "Bearer " + TOKEN);
    assert.equal(call.o.credentials, "omit"); assert.equal(call.o.redirect, "error"); assert.equal(call.o.cache, "no-store"); assert.equal(call.o.referrerPolicy, "no-referrer");
  }
  assert.ok(Object.isFrozen(NP.TARGET) && Object.isFrozen(NP.ROUTES) && Object.isFrozen(NP.ROUTES.put));
  assert.throws(() => { "use strict"; NP.TARGET.repo = "stock"; });
});

test("wrong repository or branch: another name, a public repo, archived, read-only token, missing repo or branch are refused", async () => {
  const cases = [[{ full_name: "Arnavdev11/stock" }, /different repository/], [{ full_name: "arnavdev11/stocklens-news" }, /different repository/],
    [{ private: false }, /not private/], [{ archived: true }, /archived/], [{ permissions: { push: false } }, /can read but not write/], [{ permissions: undefined }, /can read but not write/]];
  for (const [repo, re] of cases) await assert.rejects(NP.checkTarget(clientFor(new FakeGitHub({ repo }))), re, JSON.stringify(repo));
  const g1 = new FakeGitHub(); g1.next.push([404, { message: "Not Found" }]);
  await assert.rejects(NP.checkTarget(clientFor(g1)), /was not found/);
  const g2 = new FakeGitHub(); g2.branch = false;
  await assert.rejects(NP.checkTarget(clientFor(g2)), /Branch 'main' does not exist/);
  const g3 = new FakeGitHub(); g3.next.push([403, { message: "Resource not accessible" }]);
  await assert.rejects(NP.checkTarget(clientFor(g3)), (e) => e.kind === "forbidden");
});

test("API errors: rate limits (primary, secondary, 429), conflicts, 422, server errors, network failure and timeout", async () => {
  const reset = String(Math.floor(Date.now() / 1000) + 600);
  const expect = [[[403, { message: "API rate limit exceeded" }, { "x-ratelimit-remaining": "0", "x-ratelimit-reset": reset }], "rate_limited"],
    [[403, { message: "You have exceeded a secondary rate limit" }, { "retry-after": "120" }], "rate_limited"],
    [[429, { message: "Too many" }, { "retry-after": "30" }], "rate_limited"],
    [[409, { message: "conflict" }], "conflict"], [[422, { message: "sha wasn't supplied" }], "invalid"], [[502, "<html>bad gateway</html>"], "server"],
    [[301, ""], "unexpected"], ["network", "network"]];
  for (const [resp, kind] of expect) {
    const gh = new FakeGitHub(); gh.next.push(resp);
    await assert.rejects(clientFor(gh).call("repo"), (e) => e.kind === kind, kind);
  }
  const gh = new FakeGitHub(); gh.next.push([403, {}, { "x-ratelimit-remaining": "0", "x-ratelimit-reset": reset }]);
  await assert.rejects(clientFor(gh).call("repo"), (e) => e.waitSeconds > 500 && e.waitSeconds <= 600);
  const old = NP.TIMEOUT_MS; NP.TIMEOUT_MS = 50;
  try { const g = new FakeGitHub(); g.next.push("hang"); await assert.rejects(clientFor(g).call("repo"), (e) => e.kind === "timeout"); }
  finally { NP.TIMEOUT_MS = old; }
});

test("publishing: first publication, read back identical; one commit with the exact bytes and the previous sha", async () => {
  const gh = new FakeGitHub();
  const { st, signer } = await readyVault(2);
  const e1 = await G.exportPublication(st, signer, NOW);
  let k = await connect(gh, e1.doc);
  assert.equal(k.remote.exists, false);
  assert.equal(k.plan.compare, "new"); assert.equal(k.plan.diff.added.length, 2);
  assert.deepEqual(k.plan.needs.map((n) => n.id), ["final"]);
  await assert.rejects(NP.publish(k.c, e1.text, e1.doc, k.plan, {}), (e) => e.kind === "unconfirmed");
  assert.equal(gh.commits, 0);
  const r1 = await NP.publish(k.c, e1.text, e1.doc, k.plan, { final: true });
  assert.equal(gh.file.text, e1.text, "byte for byte");
  assert.ok(r1.verified); assert.match(r1.url, /^https:\/\/github\.com\/Arnavdev11\/stocklens-news\/commit\/[0-9a-f]{40}$/);
  const put = gh.calls.find((c) => c.o.method === "PUT"), body = JSON.parse(put.o.body);
  assert.deepEqual(Object.keys(body).sort(), ["branch", "content", "message"]);
  assert.equal(body.branch, "main");
  // second publication carries the previous sha
  NA.state.unapprove(st, st.items.find((i) => i.state === "approved").id, NOW);
  const e2 = await G.exportPublication(st, signer, later(5));
  k = await connect(gh, e2.doc);
  assert.equal(k.plan.compare, "new"); assert.equal(k.plan.diff.removed.length, 1);
  assert.deepEqual(k.plan.needs.map((n) => n.id), ["removed", "final"]);
  await assert.rejects(NP.publish(k.c, e2.text, e2.doc, k.plan, { final: true }), (e) => e.kind === "unconfirmed");
  const prev = gh.file.sha;
  await NP.publish(k.c, e2.text, e2.doc, k.plan, allTicks(k.plan));
  assert.equal(JSON.parse(gh.calls.filter((c) => c.o.method === "PUT")[1].o.body).sha, prev);
  assert.equal(gh.commits, 2);
});

test("replay and duplicates at the Publisher: the same file twice, an older export, a conflicting number, changed items", async () => {
  const gh = new FakeGitHub();
  const { st, signer, added } = await readyVault(2);
  const e1 = await G.exportPublication(st, signer, NOW);
  let k = await connect(gh, e1.doc);
  await NP.publish(k.c, e1.text, e1.doc, k.plan, allTicks(k.plan));
  k = await connect(gh, e1.doc);
  assert.equal(k.plan.compare, "same"); assert.match(k.plan.blocked, /already on GitHub/);
  await assert.rejects(NP.publish(k.c, e1.text, e1.doc, k.plan, allTicks(k.plan)), (e) => e.kind === "blocked");
  const e2 = await G.exportPublication(st, signer, later(1));
  k = await connect(gh, e2.doc);
  assert.equal(k.plan.diff.unchanged.length, 2); assert.equal(k.plan.diff.added.length, 0);
  await NP.publish(k.c, e2.text, e2.doc, k.plan, allTicks(k.plan));
  k = await connect(gh, e1.doc);                                                    // replay of the older export
  assert.equal(k.plan.compare, "older"); assert.match(k.plan.blocked, /older than the one on GitHub/);
  await assert.rejects(NP.publish(k.c, e1.text, e1.doc, k.plan, allTicks(k.plan)), (e) => e.kind === "blocked");
  const same = await signRaw(signer, Object.assign({}, e2.doc.payload, { count: 1, items: e2.doc.payload.items.slice(0, 1) }), st.signing.public_key);
  k = await connect(gh, same);
  assert.equal(k.plan.compare, "conflict"); assert.ok(k.plan.blocked);
  // a changed item needs its own tick
  await NA.state.edit(st, added[0].id, { headline: "HAL wins a defence order" }, NOW);
  NA.state.approve(st, added[0].id, true, "", NOW);
  const e3 = await G.exportPublication(st, signer, later(2));
  k = await connect(gh, e3.doc);
  assert.equal(k.plan.diff.changed.length, 1);
  assert.deepEqual(k.plan.needs.map((n) => n.id), ["changed", "final"]);
  assert.equal(gh.commits, 2, "no commit for any refused case");
});

test("the file on GitHub is untrusted: invalid, tampered, oversized or signed by another key needs an explicit replace tick", async () => {
  const { st, signer } = await readyVault(2), other = await readyVault(1);
  const e1 = await G.exportPublication(st, signer, NOW);
  for (const text of ["<script>alert(1)</script>", e1.text.replace("HAL", "HAX"), (await G.exportPublication(other.st, other.signer, NOW)).text]) {
    const gh = new FakeGitHub(); gh.file = { text, sha: gh.sha(text) };
    const k = await connect(gh, e1.doc);
    assert.equal(k.remote.doc, null); assert.ok(k.remote.problems.length);
    assert.equal(k.plan.needs[0].id, "replace_invalid");
    await NP.publish(k.c, e1.text, e1.doc, k.plan, allTicks(k.plan));
    assert.equal(gh.file.text, e1.text);
  }
  const gh = new FakeGitHub(); const big = "x".repeat(1024 * 1024 + 10); gh.file = { text: big, sha: gh.sha(big) };
  const k = await connect(gh, e1.doc);
  assert.ok(gh.calls.some((c) => c.o.headers.Accept === "application/vnd.github.raw+json"), "files over 1 MB are read raw");
  assert.equal(k.remote.doc, null);
});

test("a stale sha at publish time (someone changed the file after the preview) gives a conflict and no commit", async () => {
  const gh = new FakeGitHub();
  const { st, signer } = await readyVault(1);
  const e1 = await G.exportPublication(st, signer, NOW);
  const k = await connect(gh, e1.doc);
  gh.file = { text: "changed meanwhile", sha: gh.sha("changed meanwhile") };
  await assert.rejects(NP.publish(k.c, e1.text, e1.doc, k.plan, allTicks(k.plan)), (e) => e.kind === "conflict");
  assert.equal(gh.file.text, "changed meanwhile");
});

test("an unexpected commit answer is not reported as success; a commit link is shown only for this repository", async () => {
  const { st, signer } = await readyVault(1);
  const e1 = await G.exportPublication(st, signer, NOW);
  const gh = new FakeGitHub();
  const k = await connect(gh, e1.doc);
  gh.next.push([201, { content: { path: "other.json" }, commit: { sha: "a".repeat(40) } }]);
  await assert.rejects(NP.publish(k.c, e1.text, e1.doc, k.plan, allTicks(k.plan)), (e) => e.kind === "unexpected");
  const gh2 = new FakeGitHub(); const k2 = await connect(gh2, e1.doc);
  gh2.next.push([201, { content: { path: "news/approved_news.json" }, commit: { sha: "b".repeat(40), html_url: "https://evil.example/commit/" + "b".repeat(40) } }]);
  const r = await NP.publish(k2.c, e1.text, e1.doc, k2.plan, allTicks(k2.plan));
  assert.equal(r.url, null); assert.equal(r.verified, false);
});

test("the export with non-ASCII text is committed as exact UTF-8 bytes", async () => {
  const { st, signer } = await readyVault(1);
  const { doc } = await G.exportPublication(st, signer, NOW);
  const items = [Object.assign({}, doc.payload.items[0], { summary: "Hindustan Aeronautics said it received an order worth ₹1,200 crore — per its filing (naïve test)." })];
  const d = await signRaw(signer, Object.assign({}, doc.payload, { items }), st.signing.public_key), text = P.canonical(d);
  assert.deepEqual(P.parse(text).problems, []);
  const gh = new FakeGitHub(); const k = await connect(gh, d);
  const r = await NP.publish(k.c, text, d, k.plan, allTicks(k.plan));
  assert.ok(r.verified); assert.equal(gh.file.text, text);
});

// ================================================================================================ static checks of the code and the built pages
const read = (p) => fs.readFileSync(p, "utf8");
test("Publisher code: no storage, cookies, eval, HTML insertion or other hosts; the UI never touches the vault", () => {
  const files = ["publisher.js", "ui.js"].map((f) => [f, read(path.join(PUBWEB, "src", f))]);
  for (const [f, src] of files) {
    for (const bad of [/localStorage/, /sessionStorage/, /indexedDB/, /document\.cookie/, /\bcaches\b/, /innerHTML/, /outerHTML/, /insertAdjacentHTML/, /document\.write/,
      /\beval\s*\(/, /new Function\s*\(/, /XMLHttpRequest/, /WebSocket/, /EventSource/, /sendBeacon/, /importScripts/, /new Worker/, /postMessage/, /location\.(hash|search|href)\s*=/, /console\./])
      assert.ok(!bad.test(src), f + " uses " + bad);
    const hosts = [...src.replace(/\\/g, "").matchAll(/https?:\/\/([a-z0-9.-]+)/gi)].map((m) => m[1]);
    for (const h of hosts) assert.ok(["api.github.com", "github.com"].includes(h), f + " names " + h);
  }
  for (const f of [path.join(PUBWEB, "src", "ui.js"), path.join(PUBWEB, "src", "publisher.js"), path.join(WEB, "src", "ui.js")])
    assert.doesNotThrow(() => new vm.Script(read(f), { filename: f }), f + " must compile");
  const ui = files[1][1];
  assert.ok(!/NA\.vault|NA\.signing|\.slnvault/.test(ui), "the Publisher UI never opens a vault or a signing key");
  assert.ok(!/\bfetch\s*\(/.test(read(path.join(WEB, "src", "core.js"))), "core.js still makes no connection");
});

test("built pages: Publisher CSP allows only api.github.com; News Admin still allows no connection; both match their sources", () => {
  const pubHtml = read(path.join(PUBWEB, "StockLensNewsPublisher.html")), adminHtml = read(path.join(WEB, "StockLensNewsAdmin.html"));
  const csp = (h) => h.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1];
  const pc = csp(pubHtml), ac = csp(adminHtml);
  assert.match(pc, /connect-src https:\/\/api\.github\.com;/);
  assert.match(pc, /default-src 'none'/); assert.match(pc, /form-action 'none'/); assert.match(pc, /base-uri 'none'/); assert.match(pc, /img-src 'none'/); assert.match(pc, /frame-src 'none'/);
  assert.ok(!/unsafe-inline|unsafe-eval|\*|http:/.test(pc), pc);
  assert.equal((pc.match(/https:\/\//g) || []).length, 1, "exactly one allowed origin");
  assert.match(ac, /connect-src 'none'/);
  assert.ok(!/api\.github\.com/.test(adminHtml), "the News Admin page names no GitHub address");
  assert.equal((pubHtml.match(/<script/g) || []).length, 1); assert.equal((adminHtml.match(/<script/g) || []).length, 1);
  assert.match(pubHtml, /<meta name="referrer" content="no-referrer">/);
  global.NA = NA;
  assert.equal(require(path.join(PUBWEB, "build.js")).build(""), pubHtml, "the Publisher page matches its sources");
});
