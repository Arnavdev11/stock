/*
 * StockLens News Publisher - logic (no DOM). Sends one signed publication file, made by the offline News Admin, to the private
 * GitHub repository Arnavdev11/stocklens-news. Runs in the browser and in Node.js tests (with a fake fetch).
 *
 *   - one fixed target: owner, repository, branch and path are constants; there is no way to name another repository
 *   - an exact list of GitHub API calls (NP.ROUTES); URLs are built only from it, and only https://api.github.com is used
 *   - the token is a fine-grained personal access token (github_pat_...), held by the caller in memory only, and sent only in
 *     the Authorization header of these calls; this file never stores it
 *   - the file is committed byte for byte, so the website build can check the same signature
 */
(function (root) {
  "use strict";
  var NA = root.NA, P = NA.publication;
  var NP = {};
  NP.VERSION = "1.0.0";
  NP.TARGET = Object.freeze({ owner: "Arnavdev11", repo: "stocklens-news", branch: "main", path: "news/approved_news.json" });
  NP.FULL_NAME = NP.TARGET.owner + "/" + NP.TARGET.repo;
  NP.API = "https://api.github.com";
  NP.TIMEOUT_MS = 20000;
  NP.IDLE_MS = 5 * 60 * 1000;
  NP.PINNED_PUBLIC_KEY = "";          // optional: set at build time (build.js --pin-key) to accept only one signing key
  var base = "/repos/" + NP.TARGET.owner + "/" + NP.TARGET.repo;
  NP.ROUTES = Object.freeze({
    repo: Object.freeze({ method: "GET", path: base }),
    branch: Object.freeze({ method: "GET", path: base + "/branches/" + NP.TARGET.branch }),
    file: Object.freeze({ method: "GET", path: base + "/contents/" + NP.TARGET.path + "?ref=" + NP.TARGET.branch }),
    fileRaw: Object.freeze({ method: "GET", path: base + "/contents/" + NP.TARGET.path + "?ref=" + NP.TARGET.branch, accept: "application/vnd.github.raw+json" }),
    put: Object.freeze({ method: "PUT", path: base + "/contents/" + NP.TARGET.path }),
    rate: Object.freeze({ method: "GET", path: "/rate_limit" })
  });

  // ---------------------------------------------------------------------------------------------- token
  NP.tokenProblem = function (t) {
    if (typeof t !== "string" || !t) return "Paste the fine-grained token first.";
    if (/\s/.test(t)) return "The token contains spaces or line breaks; paste it again.";
    if (/^(ghp|gho|ghu|ghs|ghr)_/.test(t)) return "This is a classic or app token. Only a fine-grained token (it starts with github_pat_) limited to " + NP.FULL_NAME + " is accepted.";
    if (!/^github_pat_[A-Za-z0-9_]{22,255}$/.test(t)) return "This does not look like a fine-grained GitHub token (github_pat_...).";
    return null;
  };

  // ---------------------------------------------------------------------------------------------- GitHub client
  function GitHubError(kind, message, extra) { this.name = "GitHubError"; this.kind = kind; this.message = message; Object.assign(this, extra || {}); }
  GitHubError.prototype = Object.create(Error.prototype);
  NP.GitHubError = GitHubError;
  function header(res, name) { try { return res.headers.get(name); } catch (e) { return null; } }
  function waitSeconds(res, nowMs) {
    var ra = header(res, "retry-after");
    if (ra && /^\d{1,6}$/.test(ra)) return +ra;
    var reset = header(res, "x-ratelimit-reset");
    if (reset && /^\d{1,12}$/.test(reset)) return Math.max(0, Math.ceil(+reset - nowMs / 1000));
    return 60;
  }
  /* fetchImpl: window.fetch (or a fake); tokenOf: () => token string held by the caller */
  NP.client = function (fetchImpl, tokenOf, nowFn) {
    nowFn = nowFn || function () { return Date.now(); };
    async function call(name, body) {
      if (!Object.prototype.hasOwnProperty.call(NP.ROUTES, name)) throw new GitHubError("unexpected", "not an allowed GitHub call");
      var r = NP.ROUTES[name], token = tokenOf();
      var bad = NP.tokenProblem(token);
      if (bad) throw new GitHubError("auth", bad);
      var headers = { "Accept": r.accept || "application/vnd.github+json", "Authorization": "Bearer " + token, "X-GitHub-Api-Version": "2022-11-28" };
      if (body !== undefined) headers["Content-Type"] = "application/json";
      var ctl = typeof AbortController !== "undefined" ? new AbortController() : null, timer = null, res;
      try {
        var pending = fetchImpl(NP.API + r.path, { method: r.method, headers: headers, body: body === undefined ? undefined : JSON.stringify(body),
          credentials: "omit", cache: "no-store", redirect: "error", referrerPolicy: "no-referrer", mode: "cors", signal: ctl ? ctl.signal : undefined });
        var timeout = new Promise(function (_, reject) { timer = setTimeout(function () { if (ctl) ctl.abort(); reject(new GitHubError("timeout", "GitHub did not answer within " + NP.TIMEOUT_MS / 1000 + " seconds.")); }, NP.TIMEOUT_MS); });
        res = await Promise.race([pending, timeout]);
      } catch (e) {
        if (e instanceof GitHubError) throw e;
        throw new GitHubError("network", "Could not reach GitHub (network problem, or the connection was blocked).");
      } finally { clearTimeout(timer); }
      var text = "";
      try { text = await res.text(); } catch (e) { throw new GitHubError("network", "The answer from GitHub was cut off."); }
      if (text.length > 6 * 1024 * 1024) throw new GitHubError("unexpected", "The answer from GitHub was larger than expected.");
      var s = res.status, json = null;
      if (!r.accept) { try { json = text ? JSON.parse(text) : null; } catch (e) { json = null; } }
      var remaining = header(res, "x-ratelimit-remaining");
      if ((s === 403 || s === 429) && (remaining === "0" || header(res, "retry-after") || /rate limit/i.test(json && json.message || ""))) {
        var w = waitSeconds(res, nowFn());
        throw new GitHubError("rate_limited", "GitHub's rate limit was reached. Wait about " + Math.ceil(w / 60) + " minute" + (w > 60 ? "s" : "") + " and try again.", { waitSeconds: w });
      }
      if (s === 401) throw new GitHubError("auth", "GitHub refused the token: it is wrong, expired or revoked.");
      if (s === 403) throw new GitHubError("forbidden", "The token is not allowed to do this. It needs Contents: Read and write on " + NP.FULL_NAME + " only.");
      if (s === 404) throw new GitHubError("not_found", "Not found.", { status: 404 });
      if (s === 409) throw new GitHubError("conflict", "The file on GitHub changed since it was read. Check again and review the new preview.");
      if (s === 422) throw new GitHubError("invalid", "GitHub refused the change (it may have changed since it was read). Check again.");
      if (s >= 500) throw new GitHubError("server", "GitHub had an error (" + s + "). Nothing was changed by this page; try later.");
      if (s < 200 || s >= 300) throw new GitHubError("unexpected", "Unexpected answer from GitHub (" + s + ").");
      return { status: s, json: json, text: text, remaining: remaining };
    }
    return { call: call };
  };

  // ---------------------------------------------------------------------------------------------- steps
  /* the repository must be exactly the private news repository, writable with this token, and the branch must exist */
  NP.checkTarget = async function (client) {
    var repo;
    try { repo = await client.call("repo"); }
    catch (e) { if (e.kind === "not_found") throw new GitHubError("not_found", "Repository " + NP.FULL_NAME + " was not found, or the token cannot see it. Check that it exists and that the token is limited to it."); throw e; }
    var j = repo.json || {};
    if (j.full_name !== NP.FULL_NAME) throw new GitHubError("wrong_repo", "GitHub answered for a different repository (" + String(j.full_name).slice(0, 80) + "). Nothing was sent.");
    if (j.private !== true) throw new GitHubError("wrong_repo", NP.FULL_NAME + " is not private. Publishing is refused until it is private.");
    if (j.archived === true) throw new GitHubError("wrong_repo", NP.FULL_NAME + " is archived.");
    if (!j.permissions || j.permissions.push !== true) throw new GitHubError("forbidden", "The token can read but not write " + NP.FULL_NAME + " (it needs Contents: Read and write).");
    var br;
    try { br = await client.call("branch"); }
    catch (e) { if (e.kind === "not_found") throw new GitHubError("not_found", "Branch '" + NP.TARGET.branch + "' does not exist in " + NP.FULL_NAME + "."); throw e; }
    if (!br.json || br.json.name !== NP.TARGET.branch) throw new GitHubError("wrong_repo", "GitHub answered for a different branch.");
    return { full_name: j.full_name, private: true };
  };
  function decodeB64Utf8(s) {
    var clean = String(s).replace(/\n/g, "");
    if (!/^[A-Za-z0-9+/]*={0,2}$/.test(clean)) throw new Error("bad base64");
    var bin = atob(clean), u8 = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
    return new TextDecoder("utf-8", { fatal: true }).decode(u8);
  }
  function encodeUtf8B64(text) {
    var u8 = new TextEncoder().encode(text), s = "";
    for (var i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
    return btoa(s);
  }
  NP._encodeUtf8B64 = encodeUtf8B64;
  /* the file now on GitHub, treated as untrusted: -> {exists, sha, text, doc|null, problems} */
  NP.readRemote = async function (client, expectedKey) {
    var r;
    try { r = await client.call("file"); }
    catch (e) { if (e.kind === "not_found") return { exists: false, sha: null, text: null, doc: null, problems: [] }; throw e; }
    var j = r.json || {};
    if (Array.isArray(j) || j.type !== "file" || j.path !== NP.TARGET.path) throw new GitHubError("unexpected", NP.TARGET.path + " on GitHub is not a single file.");
    if (typeof j.sha !== "string" || !/^[0-9a-f]{40}([0-9a-f]{24})?$/.test(j.sha)) throw new GitHubError("unexpected", "GitHub did not give the file's version.");
    if (!Number.isInteger(j.size) || j.size < 0 || j.size > P.MAX_BYTES) return { exists: true, sha: j.sha, text: null, doc: null, problems: ["the file on GitHub is larger than " + P.MAX_BYTES + " bytes"] };
    var text;
    try {
      if (j.encoding === "base64" && typeof j.content === "string" && (j.content || j.size === 0)) text = decodeB64Utf8(j.content);
      else text = (await client.call("fileRaw")).text;
    } catch (e) {
      if (e instanceof GitHubError) throw e;
      return { exists: true, sha: j.sha, text: null, doc: null, problems: ["the file on GitHub is not UTF-8 text"] };
    }
    var parsed = P.parse(text);
    if (parsed.problems.length) return { exists: true, sha: j.sha, text: text, doc: null, problems: parsed.problems };
    var vp = await P.verify(parsed.doc, expectedKey || "");
    return { exists: true, sha: j.sha, text: text, doc: vp.length ? null : parsed.doc, problems: vp };
  };
  /* the export file chosen by the owner: strict structure, exact signed bytes, hash, signature, key and age */
  NP.loadExport = async function (text, now) {
    var parsed = P.parse(text);
    if (parsed.problems.length) return { doc: null, problems: parsed.problems };
    var p = await P.verify(parsed.doc, NP.PINNED_PUBLIC_KEY);
    if (p.length) return { doc: null, problems: p };
    p = P.ageProblems(parsed.doc, now);
    return { doc: p.length ? null : parsed.doc, problems: p };
  };
  /* what publishing would change, and which confirmations it needs */
  NP.plan = function (doc, remote) {
    var valid = remote && remote.exists && remote.doc;
    var cmp = valid ? P.compareSequence(doc, remote.doc) : "new";
    var diff = P.diff(doc.payload.items, valid ? remote.doc.payload.items : []);
    var dupes = P.possibleDuplicates(doc.payload.items);
    var blocked = null;
    if (cmp === "same") blocked = "This exact publication is already on GitHub. Nothing to do.";
    else if (cmp === "older") blocked = "This export (number " + doc.payload.sequence + ") is older than the one on GitHub (" + remote.doc.payload.sequence + "). An older publication is never sent again: make a new export in the News Admin.";
    else if (cmp === "conflict") blocked = "A different publication with the same number is on GitHub. Make a new export in the News Admin.";
    var needs = [];
    if (remote && remote.exists && !valid) needs.push({ id: "replace_invalid", text: "The file on GitHub is not a valid publication signed by this key (" + remote.problems[0] + "). I want to replace it." });
    if (diff.changed.length) needs.push({ id: "changed", text: "I confirm the " + diff.changed.length + " changed item" + (diff.changed.length === 1 ? "" : "s") + " shown below." });
    if (diff.removed.length) needs.push({ id: "removed", text: "I confirm that " + diff.removed.length + " item" + (diff.removed.length === 1 ? "" : "s") + " will be removed from the website." });
    if (dupes.length) needs.push({ id: "duplicates", text: "I have checked the " + dupes.length + " possible duplicate" + (dupes.length === 1 ? "" : "s") + " shown below." });
    needs.push({ id: "final", text: "I confirm these " + doc.payload.count + " item" + (doc.payload.count === 1 ? "" : "s") + " may be published to " + NP.FULL_NAME + "." });
    return { compare: cmp, diff: diff, duplicates: dupes, blocked: blocked, needs: needs, remoteSha: remote && remote.exists ? remote.sha : null };
  };
  NP.unconfirmed = function (plan, ticks) { return plan.needs.filter(function (n) { return !(ticks && ticks[n.id] === true); }); };
  /* one commit; then the file is read back and compared byte for byte */
  NP.publish = async function (client, text, doc, plan, ticks) {
    if (plan.blocked) throw new GitHubError("blocked", plan.blocked);
    var missing = NP.unconfirmed(plan, ticks);
    if (missing.length) throw new GitHubError("unconfirmed", "Tick every confirmation first.");
    var body = { message: "Publish news " + doc.payload.sequence + " (" + doc.payload.count + " item" + (doc.payload.count === 1 ? "" : "s") + ", key " + doc.payload.key_id + ")",
      content: encodeUtf8B64(text), branch: NP.TARGET.branch };
    if (plan.remoteSha) body.sha = plan.remoteSha;
    var r = await client.call("put", body);
    var j = r.json || {}, c = j.commit || {}, f = j.content || {};
    if (f.path !== NP.TARGET.path || typeof c.sha !== "string" || !/^[0-9a-f]{40}([0-9a-f]{24})?$/.test(c.sha)) throw new GitHubError("unexpected", "GitHub's answer did not describe the expected commit. Check the repository.");
    var url = typeof c.html_url === "string" && new RegExp("^https://github\\.com/" + NP.TARGET.owner + "/" + NP.TARGET.repo + "/commit/[0-9a-f]{40,64}$").test(c.html_url) ? c.html_url : null;
    var back = await NP.readRemote(client, doc.public_key);
    var verified = back.exists && back.text === text;
    return { commit: c.sha, url: url, verified: verified };
  };

  root.NP = NP;
  if (typeof module !== "undefined" && module.exports) module.exports = NP;
})(typeof globalThis !== "undefined" ? globalThis : this);
