/*
 * StockLens News Admin (offline page) - user interface.
 * Every element is built with createElement + textContent: imported or typed text is never interpreted as HTML.
 * No network: the page's Content-Security-Policy forbids connections, and nothing here makes one. Files are read with
 * <input type="file"> and written as downloads the owner saves.
 */
(function () {
  "use strict";
  var NA = window.NA, T = NA.text, I = NA.items, S = NA.state, DT = NA.dates, C = NA.categories;
  var IDLE_MS = 15 * 60 * 1000;
  var app = { key: null, state: null, dirty: false, view: "pending", stream: "", itemId: null, flash: "", error: "", lockedBlob: null,
    lastSealed: null, importResult: null, idleTimer: null, busy: false, signer: null, signerError: "" };

  // ---------------------------------------------------------------------------------------------- tiny DOM helpers (text only)
  function el(tag, attrs) {
    var e = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "text") e.textContent = v;
      else if (k === "cls") e.className = v;
      else if (k === "on") Object.keys(v).forEach(function (ev) { e.addEventListener(ev, v[ev]); });
      else if (k === "value") e.value = v;
      else if (k === "checked") e.checked = !!v;
      else e.setAttribute(k, v === true ? "" : String(v));
    });
    for (var i = 2; i < arguments.length; i++) {
      var c = arguments[i];
      if (c === null || c === undefined || c === false) continue;
      if (Array.isArray(c)) c.forEach(function (x) { if (x) e.appendChild(typeof x === "string" ? document.createTextNode(x) : x); });
      else e.appendChild(typeof c === "string" ? document.createTextNode(c) : c);
    }
    return e;
  }
  function $(id) { return document.getElementById(id); }
  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); return node; }
  function readable(code) {
    var rm = String(code || "").match(/^rights_unclear_for_(\w+)$/);
    if (rm) return "Reuse rights not confirmed for " + (rm[1] === "nse" || rm[1] === "bse" || rm[1] === "sebi" || rm[1] === "pib" ? rm[1].toUpperCase() : rm[1]) + " material: read the terms below before approving";
    var i = String(code || "").indexOf(":"), head = i >= 0 ? code.slice(0, i) : code, tail = i >= 0 ? code.slice(i) : "";
    head = head.replace(/_/g, " ").trim();
    return head.charAt(0).toUpperCase() + head.slice(1) + tail;
  }
  var STREAM = { corporate_announcements: "Corporate Announcements", business_market_headlines: "Business & Market Headlines" };
  var KIND = { exchange_announcement: "NSE/BSE announcement", company_press_release: "Company press release", official_press_release: "Official press release", media_news: "Media / financial news" };
  var STATE = { pending: "Pending", approved: "Approved", rejected: "Rejected", published: "Published", withdrawn: "Withdrawn" };
  var RIGHTS = { blocked: "Blocked", review: "Review", clear: "Clear" };
  function badge(cls, text) { return el("span", { cls: "badge " + cls, text: text }); }
  function field(label, input, note) { return el("label", null, el("span", { cls: "lab", text: label }), note ? el("span", { cls: "muted", text: " " + note }) : null, input); }
  function input(name, value, type, extra) { return el("input", Object.assign({ name: name, type: type || "text", value: value || "", autocomplete: "off", spellcheck: "false" }, extra || {})); }
  function area(name, value, rows, max) { var a = el("textarea", { name: name, rows: rows || 3, maxlength: max || null }); a.value = value || ""; return a; }
  function button(text, onClick, cls, disabled) { return el("button", { type: "button", cls: cls || null, disabled: !!disabled, on: { click: onClick } }, text); }
  function form(node) { var o = {}; node.querySelectorAll("input,textarea,select").forEach(function (x) { if (x.name && x.type !== "checkbox" && x.type !== "radio" && x.type !== "file") o[x.name] = x.value; }); return o; }

  function say(msg) { app.flash = msg; app.error = ""; }
  function fail(msg) { app.error = String(msg && msg.message || msg); app.flash = ""; }
  async function run(fn) {
    if (app.busy) return;
    app.busy = true; document.body.classList.add("busy");
    try { await fn(); } catch (e) { fail(e); }
    finally { app.busy = false; document.body.classList.remove("busy"); render(); }
  }
  function touch() { app.dirty = true; }
  /* the signing key is unwrapped (non-extractable, sign-only) whenever the vault is open, and dropped when it locks */
  async function unlockSigner() {
    app.signer = null; app.signerError = "";
    if (!app.state || !app.state.signing) return;
    try { app.signer = await NA.signing.unlock(app.key, app.state.signing); }
    catch (e) { app.signerError = String(e && e.message || e); }
  }

  // ---------------------------------------------------------------------------------------------- vault actions
  function stampName() { return DT.stamp().slice(0, 16).replace(/[-:]/g, "").replace("T", "-"); }
  function download(text, name, type) {
    var blob = new Blob([text], { type: type || "application/octet-stream" });
    var url = URL.createObjectURL(blob);
    var a = el("a", { href: url, download: name });
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
  }
  async function saveVault() {
    var text = await NA.vault.seal(app.key, app.state);
    app.lastSealed = text;
    download(text, "news-admin-" + stampName() + ".slnvault");
    app.dirty = false;
    say("Saved as an encrypted download (news-admin-" + stampName() + ".slnvault). Keep the newest file; older ones are backups.");
  }
  async function readFile(fileInput, maxBytes) {
    var f = fileInput.files && fileInput.files[0];
    if (!f) throw new Error("choose a file first");
    if (f.size > maxBytes) throw new Error("too_large: " + f.size + " bytes (limit " + maxBytes + ")");
    return { name: f.name, bytes: new Uint8Array(await f.arrayBuffer()) };
  }
  function wipeSecrets(scope) { (scope || document).querySelectorAll("input[type=password]").forEach(function (p) { p.value = ""; }); }

  // ---------------------------------------------------------------------------------------------- idle lock
  function resetIdle() {
    if (!app.key) return;
    clearTimeout(app.idleTimer);
    app.idleTimer = setTimeout(function () { run(lockNow); }, IDLE_MS);
  }
  async function lockNow() {
    if (!app.key) return;
    app.lockedBlob = await NA.vault.lockInMemory(app.key, app.state);
    app.key = null; app.state = null; app.itemId = null; app.importResult = null; app.signer = null;
    clearTimeout(app.idleTimer);
    say("Locked. Your data is encrypted in memory; enter the password to continue.");
  }
  ["mousedown", "keydown", "touchstart", "wheel"].forEach(function (ev) { document.addEventListener(ev, resetIdle, { passive: true }); });
  window.addEventListener("beforeunload", function (e) { if (app.dirty || app.lockedBlob) { e.preventDefault(); e.returnValue = ""; } });

  // ---------------------------------------------------------------------------------------------- screens
  function startScreen() {
    var c = el("div", { cls: "start" });
    var create = el("section", { cls: "card" }, el("h2", { text: "Create a new vault" }),
      el("p", { text: "Choose the admin password. It encrypts everything you keep here. It cannot be recovered: if you forget it, the vault cannot be opened." }),
      field("Admin password (at least 12 characters)", input("pw", "", "password", { autocomplete: "new-password" })),
      field("Type it again", input("pw2", "", "password", { autocomplete: "new-password" })),
      button("Create the encrypted vault", function () {
        var f = form(create), bad = NA.vault.passwordProblems(f.pw, f.pw2);
        if (bad.length) { fail(bad.join(" ")); wipeSecrets(create); render(); return; }
        run(async function () {
          app.key = await NA.vault.createKey(f.pw); wipeSecrets(create);
          app.state = S.empty(); app.dirty = true; app.view = "settings";
          say("Vault created. Load the stock directory below, then use “Save vault” to keep an encrypted copy.");
          resetIdle();
        });
      }));
    var fileIn = el("input", { type: "file", name: "vault", accept: ".slnvault,application/json" });
    var open = el("section", { cls: "card" }, el("h2", { text: "Open a vault file" }),
      el("p", { text: "Choose your newest .slnvault file and type its password." }),
      field("Vault file", fileIn), field("Password", input("pw", "", "password", { autocomplete: "current-password" })),
      button("Open", function () {
        var pw = form(open).pw;
        run(async function () {
          var f = await readFile(fileIn, NA.vault.MAX_BYTES);
          var text = new TextDecoder().decode(f.bytes);
          var res = await NA.vault.open(text, pw);
          wipeSecrets(open);
          app.key = res.key; app.state = res.state; app.lastSealed = text; app.dirty = false; app.view = "pending";
          await unlockSigner();
          say("Opened " + f.name + ".");
          resetIdle();
        }).then(function () { wipeSecrets(open); });
      }));
    c.appendChild(create); c.appendChild(open);
    c.appendChild(el("p", { cls: "muted center", text: "This page works offline. It cannot connect to the internet, sends nothing anywhere and installs nothing. Your news is kept only in the encrypted vault file you save." }));
    return c;
  }
  function lockedScreen() {
    var s = el("section", { cls: "card narrow" }, el("h2", { text: "Locked" }),
      el("p", { text: "The page locked itself after 15 minutes without activity. Your work, including unsaved changes, is encrypted in memory." }),
      field("Password", input("pw", "", "password", { autocomplete: "current-password" })));
    s.appendChild(button("Unlock", function () {
      var pw = form(s).pw;
      run(async function () {
        var res = await NA.vault.open(app.lockedBlob, pw);
        wipeSecrets(s);
        app.key = res.key; app.state = res.state; app.lockedBlob = null; await unlockSigner(); say("Unlocked."); resetIdle();
      }).then(function () { wipeSecrets(s); });
    }));
    s.appendChild(button("Close without saving", function () {
      if (!window.confirm("Discard the locked, unsaved work? Your last saved vault file is not affected.")) return;
      app.lockedBlob = null; app.dirty = false; say("Closed."); render();
    }, "danger"));
    return s;
  }

  function nav() {
    var c = S.counts(app.state), n = el("nav");
    [["pending", "Pending (" + c.pending + ")"], ["approved", "Approved (" + c.approved + ")"], ["rejected", "Rejected (" + c.rejected + ")"],
      ["published", "Published (" + c.published + ")"], ["import", "Import saved feed"], ["add", "Add one item"], ["preview", "Publishing"],
      ["activity", "Activity"], ["settings", "Settings"]].forEach(function (v) {
      n.appendChild(button(v[1], function () { app.view = v[0]; app.itemId = null; say(""); render(); }, app.view === v[0] && !app.itemId ? "tab on" : "tab"));
    });
    return n;
  }
  function topbar() {
    var bar = el("div", { cls: "actions" });
    bar.appendChild(app.dirty ? badge("review", "Unsaved changes") : badge("clear", "Saved"));
    bar.appendChild(button("Save vault", function () { run(saveVault); }));
    bar.appendChild(button("Lock", function () { run(lockNow); }, "ghost"));
    return bar;
  }

  function itemCard(it) {
    var who = it.company ? it.company.symbol : (it.market_wide ? "Market-wide" : "No symbol");
    var flags = [badge("stream", STREAM[it.stream]), badge(it.rights.status, "Rights: " + RIGHTS[it.rights.status]), badge("state", STATE[it.state])];
    if (it.problems.length) flags.push(badge("blocked", it.problems.length + " to fix"));
    if (it.duplicates.length) flags.push(badge("dup", "Possible duplicate"));
    if (it.routine) flags.push(badge("muted", "Routine filing"));
    if (/^feed:/.test(it.origin.input || "")) flags.push(badge("muted", "From saved " + it.origin.input.slice(5).toUpperCase() + " feed"));
    return el("article", { cls: "card item" }, el("div", { cls: "meta" }, flags),
      el("h3", null, button(it.headline || it.source_headline || "(no headline yet)", function () { app.itemId = it.id; say(""); render(); }, "link")),
      el("p", { cls: "summary", text: it.summary || "(no summary yet)" }),
      el("div", { cls: "meta", text: who + " · " + DT.pretty(it.published_at) + " · " + (it.source_name || "no source") }),
      el("div", { cls: "chips" }, it.categories.map(function (c) { return el("span", { cls: "chip", text: c }); })));
  }
  function listView(state) {
    var items = app.state.items.filter(function (it) { return it.state === state && (!app.stream || it.stream === app.stream); })
      .sort(function (a, b) { return String(b.published_at || b.added_at).localeCompare(String(a.published_at || a.added_at)); });
    var sel = el("select", { name: "stream", on: { change: function (e) { app.stream = e.target.value; render(); } } },
      el("option", { value: "", text: "All" }), el("option", { value: "corporate_announcements", text: STREAM.corporate_announcements }),
      el("option", { value: "business_market_headlines", text: STREAM.business_market_headlines }));
    sel.value = app.stream;
    return el("div", null, el("h1", { text: STATE[state] }), field("Section", sel),
      items.length ? items.map(itemCard) : el("p", { cls: "muted", text: "Nothing here." }));
  }

  function list(cls, title, xs) {
    if (!xs.length) return null;
    return el("div", { cls: "box " + cls }, el("h3", { text: title }), el("ul", null, xs.map(function (x) { return el("li", { text: readable(x) }); })));
  }
  function itemView(it) {
    var comp = it.company || {}, pub = it.published_at || "";
    var f = el("div", { cls: "main card" });
    f.appendChild(field("Headline (your wording)", input("headline", it.headline, "text", { maxlength: 160 })));
    f.appendChild(field("Summary (your own, at most 2 lines)", area("summary", it.summary, 3, 280)));
    var cats = el("fieldset", null, el("legend", { text: "Categories" }), el("div", { cls: "cats" }, C.CATEGORIES.map(function (c) {
      return el("label", { cls: "check" }, el("input", { type: "checkbox", name: "cat", value: c, checked: it.categories.indexOf(c) >= 0 }), " " + c);
    })), el("p", { cls: "muted", text: "Suggested: " + it.category_suggestions.map(function (s) { return s.category + " (" + s.rule + ")"; }).join(", ") }));
    f.appendChild(cats);
    var symbolInput = input("symbol", comp.symbol || (it.market_wide ? "MARKET-WIDE" : ""), "text", { maxlength: 20 });
    if (it.symbol_candidates.length) {
      var pick = el("fieldset", null, el("legend", { text: "Pick the company (from the stock directory)" }));
      it.symbol_candidates.forEach(function (c) {
        pick.appendChild(el("label", { cls: "check" }, el("input", { type: "radio", name: "pick", value: c.symbol, on: { change: function () { symbolInput.value = c.symbol; } } }), " " + c.symbol + " · " + c.name));
      });
      if (it.stream === "business_market_headlines") pick.appendChild(el("label", { cls: "check" }, el("input", { type: "radio", name: "pick", value: "MARKET-WIDE", on: { change: function () { symbolInput.value = "MARKET-WIDE"; } } }), " Market-wide"));
      f.appendChild(pick);
    }
    f.appendChild(field("NSE symbol", symbolInput, "verified against the stock directory"));
    f.appendChild(field("Publication date", input("date", pub.slice(0, 10)), "YYYY-MM-DD or DD-MM-YYYY"));
    f.appendChild(field("Publication time (IST)", input("time", pub.indexOf("T") > 0 ? pub.slice(11, 16) : ""), "HH:MM, optional"));
    f.appendChild(field("Source name", input("source_name", it.source_name, "text", { maxlength: 80 })));
    f.appendChild(field("Original link (https)", input("source_url", it.source_url, "text", { maxlength: 500 }), "copy it into your browser to check the source"));
    f.appendChild(field("Source headline as published", input("source_headline", it.source_headline), "private"));
    f.appendChild(field("Source text", area("source_text", it.source_text, 4, 1000), "private · max 1,000 characters"));
    f.appendChild(field("Private note", area("note", it.note, 2, 500), "private"));
    f.appendChild(button("Save and re-check", function () {
      var v = form(f);
      v.categories = Array.prototype.map.call(f.querySelectorAll("input[name=cat]:checked"), function (x) { return x.value; });
      delete v.pick;
      run(async function () { await S.edit(app.state, it.id, v); touch(); say("Saved and re-checked. Remember “Save vault” to keep the change."); });
    }));
    if (it.state === "approved") f.appendChild(el("p", { cls: "muted", text: "Saving an approved item moves it back to pending." }));

    var side = el("aside");
    var r = it.rights;
    side.appendChild(el("div", { cls: "box rights " + r.status }, el("h3", { text: "Rights: " + RIGHTS[r.status] }),
      el("p", { text: r.reasons.map(readable).join("; ") || "Known reuse terms; attribution still required." }),
      el("p", { cls: "muted", text: r.terms_note }), it.rights_review ? el("p", { text: "Reviewed " + it.rights_review.at }) : null));
    var probs = list("problems", "Fix before approval", it.problems); if (probs) side.appendChild(probs);
    if (it.duplicates.length) side.appendChild(el("div", { cls: "box warnings" }, el("h3", { text: "Possible duplicates" }), el("ul", null, it.duplicates.map(function (d) {
      var o = S.find(app.state, d.id);
      return el("li", null, button(o ? (o.headline || o.source_headline || d.id) : d.id, function () { app.itemId = d.id; render(); }, "link"), " (" + d.reason.replace(/_/g, " ") + ")");
    }))));
    var warns = list("warnings", "Notes", it.warnings); if (warns) side.appendChild(warns);

    var acts = el("div", { cls: "box" }, el("h3", { text: "Decision" }));
    if (it.state === "pending") {
      var tick = el("input", { type: "checkbox", name: "rights_reviewed" }), note = input("review_note", "", "text", { maxlength: 300 });
      if (r.status === "review") { acts.appendChild(el("label", { cls: "check" }, tick, " I have reviewed the rights for this item")); acts.appendChild(field("Review note", note, "private, optional")); }
      var blocked = it.problems.length > 0 || r.status === "blocked";
      acts.appendChild(button("Approve", function () {
        run(async function () { S.approve(app.state, it.id, tick.checked, note.value); touch(); say("Approved. It is now in the publishing preview (nothing is published)."); });
      }, null, blocked));
      if (blocked) acts.appendChild(el("p", { cls: "muted", text: "Fix the items in red first." }));
    }
    if (it.state === "pending" || it.state === "approved") {
      var reason = input("reason", "", "text", { maxlength: 500 });
      acts.appendChild(field("Reason for rejecting (private)", reason));
      acts.appendChild(button("Reject", function () { run(async function () { S.reject(app.state, it.id, reason.value); touch(); say("Rejected."); }); }, "danger"));
    }
    if (it.state === "approved") acts.appendChild(button("Move back to pending", function () { run(async function () { S.unapprove(app.state, it.id); touch(); say("Moved back to pending."); }); }));
    if (it.state === "rejected") {
      acts.appendChild(el("p", { text: "Rejected: " + it.rejection_reason }));
      acts.appendChild(button("Restore to pending", function () { run(async function () { S.restore(app.state, it.id); touch(); say("Restored to pending."); }); }));
    }
    side.appendChild(acts);
    side.appendChild(el("div", { cls: "box" }, el("h3", { text: "Source" }), el("p", { text: KIND[it.kind] + " · " + STREAM[it.stream] }),
      el("p", { cls: "muted wrap", text: (it.source_name || "no source") + " · " + (it.source_url || "no link") + " · symbol " + it.symbol_status.replace(/_/g, " ") })));
    var hist = app.state.events.filter(function (e) { return e.item_id === it.id; }).slice(-20).reverse();
    side.appendChild(el("div", { cls: "box" }, el("h3", { text: "History" }), el("ul", { cls: "muted" }, hist.map(function (e) { return el("li", { text: e.at + " · " + e.action }); }))));
    return el("div", null, el("p", null, button("← Back to the list", function () { app.itemId = null; render(); }, "link")),
      el("h1", { text: it.headline || it.source_headline || "Untitled" }), el("p", null, badge("state", STATE[it.state]), badge("stream", STREAM[it.stream])),
      el("div", { cls: "cols" }, f, side));
  }

  function importView() {
    var wrap = el("div", null, el("h1", { text: "Import a saved NSE or BSE feed" }));
    wrap.appendChild(el("section", { cls: "card" },
      el("p", { text: "Open the exchange's official announcements feed or page in your own browser, save it (Ctrl+S), then choose that file here. The file is read on this computer only; nothing is fetched or sent." }),
      el("p", { cls: "muted", text: "Accepted: saved RSS/Atom feeds (.xml) and saved web pages (.html, .htm), up to 5 MB and 500 announcements. Everything imported starts as Pending with rights set to Review." })));
    var ex = el("select", { name: "exchange" }, el("option", { value: "NSE", text: "NSE" }), el("option", { value: "BSE", text: "BSE" }));
    var fileIn = el("input", { type: "file", name: "feed", accept: ".xml,.rss,.atom,.html,.htm,.txt" });
    var card = el("section", { cls: "card" }, field("Exchange the file came from", ex), field("Saved feed or page", fileIn));
    card.appendChild(button("Read the file", function () {
      run(async function () {
        var f = await readFile(fileIn, NA.feeds.MAX_BYTES);
        var res = NA.feeds.parse(f.bytes, ex.value);
        // preview: prepare items without storing them
        var dir = S.directoryOf(app.state), pool = app.state.items.slice(), rows = [];
        for (var i = 0; i < res.records.length; i++) {
          var it = await I.prepare(res.records[i], dir, pool, new Date());
          var exists = !!S.find(app.state, it.id);
          rows.push({ draft: res.records[i], item: it, exists: exists, include: !exists });
          pool.push(it);
        }
        app.importResult = { file: f.name, exchange: ex.value, format: res.format, warnings: res.warnings, rows: rows };
        say("Read " + rows.length + " announcement" + (rows.length === 1 ? "" : "s") + " from " + f.name + ". Check them below, then add them to Pending.");
      });
    }));
    wrap.appendChild(card);
    var r = app.importResult;
    if (r) {
      var tbl = el("table", null, el("tr", null, ["Add", "Exchange", "Published", "Symbol", "Company", "Subject", "Link", "Rights", "Notes"].map(function (h) { return el("th", { text: h }); })));
      r.rows.forEach(function (row) {
        var it = row.item, box = el("input", { type: "checkbox", checked: row.include, disabled: row.exists, on: { change: function (e) { row.include = e.target.checked; } } });
        var notes = [];
        if (row.exists) notes.push("Already in the vault");
        if (it.duplicates.length) notes.push("Possible duplicate");
        notes = notes.concat(it.problems.map(readable)).concat(row.draft.warnings.map(readable));
        tbl.appendChild(el("tr", null, el("td", null, box), el("td", { text: row.draft.source_name }), el("td", { text: DT.pretty(it.published_at) }),
          el("td", { text: it.company ? it.company.symbol + " ✓" : (row.draft.symbol || "—") }), el("td", { text: row.draft.company }),
          el("td", { text: it.source_headline }), el("td", { cls: "wrap", text: it.source_url || "none" }),
          el("td", null, badge(it.rights.status, RIGHTS[it.rights.status])), el("td", { cls: "small", text: notes.join(" · ") })));
      });
      var sec = el("section", { cls: "card" }, el("h2", { text: r.file + " · " + r.exchange + " · " + r.format }),
        r.warnings.length ? el("ul", null, r.warnings.map(function (w) { return el("li", { text: w }); })) : null, el("div", { cls: "scroll" }, tbl));
      sec.appendChild(button("Add the ticked announcements to Pending", function () {
        run(async function () {
          var drafts = r.rows.filter(function (x) { return x.include && !x.exists; }).map(function (x) { return x.draft; });
          var res = await S.addDrafts(app.state, drafts);
          touch(); app.importResult = null; app.view = "pending";
          say("Added " + res.added.length + " item" + (res.added.length === 1 ? "" : "s") + " as Pending (rights: Review)." + (res.skipped.length ? " " + res.skipped.length + " already existed." : "") + " Nothing was approved or published.");
        });
      }));
      sec.appendChild(button("Discard this import", function () { app.importResult = null; say("Import discarded."); render(); }, "ghost"));
      wrap.appendChild(sec);
    }
    return wrap;
  }

  function addView() {
    var kind = el("select", { name: "kind" }, Object.keys(KIND).map(function (k) { return el("option", { value: k, text: KIND[k] }); }));
    var category = el("select", { name: "categories", required: true },
      el("option", { value: "", text: "Select one category" }),
      C.CATEGORIES.map(function (c) { return el("option", { value: c, text: c }); }));
    var f = el("section", { cls: "card" }, field("Type of news", kind),
      field("Headline (your wording)", input("headline", "", "text", { maxlength: 160 })), field("Summary (your own, at most 2 lines)", area("summary", "", 3, 280)),
      field("NSE symbol", input("symbol", ""), "or MARKET-WIDE for a headline"), field("Company name", input("company", "")),
      field("Publication date", input("date", ""), "DD-MM-YYYY or YYYY-MM-DD"), field("Publication time (IST)", input("time", ""), "HH:MM, optional"),
      field("Source name", input("source_name", "", "text", { maxlength: 80 })), field("Original link (https)", input("source_url", "", "text", { maxlength: 500 })),
      field("Source text", area("source_text", "", 3, 1000), "private · max 1,000 characters"),
      field("Category (select one of the 14 Admin categories)", category),
      field("Private note", area("note", "", 2, 500), "private"));
    f.appendChild(button("Add as pending", function () {
      var v = form(f);
      run(async function () {
        if (!v.categories || C.CATEGORIES.indexOf(v.categories) < 0) throw new Error("select one of the 14 Admin categories");
        if ((v.source_text || "").length > T.MAX_SOURCE_TEXT) throw new Error("source text over 1,000 characters is refused");
        var w = DT.parseWhen(v.date, v.time);
        var d = I.newDraft({ kind: kind.value, headline: v.headline, summary: v.summary, symbol: v.symbol, company: v.company, source_name: v.source_name,
          source_url: v.source_url, source_text: v.source_text, categories: v.categories, note: v.note, published_at: w.published_at });
        if (w.problem) d.warnings.push(w.problem);
        var res = await S.addDrafts(app.state, [d]);
        touch();
        if (res.added.length) { app.itemId = res.added[0].id; say("Added as pending."); } else say("This item is already in the vault.");
      });
    }));
    return el("div", null, el("h1", { text: "Add one item" }), f);
  }

  function previewView() {
    var recs = S.publicPreview(app.state), held = S.heldBack(app.state), rec = app.state.signing || null;
    var wrap = el("div", null, el("h1", { text: "Publishing" }),
      el("p", { cls: "notice", text: "This page never connects to the internet. “Export for publishing” only downloads a signed file. Sending it to GitHub is done separately, with the StockLens News Publisher page, after you check it there." }),
      el("p", { text: recs.length + " item" + (recs.length === 1 ? "" : "s") + " ready (approved, rights settled, public fields only)." }),
      held.length ? el("div", { cls: "box problems" }, el("h3", { text: "Approved but held back" }), el("ul", null, held.map(function (h) { return el("li", { text: (h[0].headline || h[0].id) + ": " + h[1].join("; ") }); }))) : null);
    var keyCard = el("section", { cls: "card" }, el("h2", { text: "Publishing key" }));
    if (!rec) {
      keyCard.appendChild(el("p", { text: "Exports are signed so that the website accepts only news that came from this vault. Create the key once. Its private half stays inside this encrypted vault and is never shown or exported; save the vault afterwards." }));
      keyCard.appendChild(button("Create the publishing key", function () {
        run(async function () {
          var made = await NA.signing.create(app.key);
          app.state.signing = made.record; app.signer = made.signer; app.signerError = ""; touch();
          say("Publishing key created (" + made.record.key_id + "). Use “Save vault” now: without the saved vault the key is lost.");
        });
      }));
    } else {
      keyCard.appendChild(el("p", null, "Key ", el("code", { text: rec.key_id }), " · created " + DT.pretty(rec.created_at.slice(0, 16)) + " · last export " + (rec.last_sequence ? String(rec.last_sequence) : "none")));
      keyCard.appendChild(el("p", { cls: "muted", text: "Check that the Publisher page shows this same key id before publishing." }));
      if (app.signerError) keyCard.appendChild(el("p", { cls: "error", text: app.signerError }));
      keyCard.appendChild(button("Download the public key (news_trust.json)", function () {
        download(NA.signing.trustFile(rec), "news_trust.json", "application/json");
        say("Downloaded news_trust.json: the public key only. It is safe to share and is what the website will check signatures against.");
        render();
      }, "ghost"));
    }
    wrap.appendChild(keyCard);
    var exp = el("section", { cls: "card" }, el("h2", { text: "Export for publishing" }),
      el("p", { text: "Makes one signed file holding every item that is ready, a full snapshot. Items you move back to pending or reject disappear from the website with the next export. A website accepts an export for 96 hours; export just before publishing." }));
    if (!recs.length) exp.appendChild(el("p", { cls: "notice", text: "Nothing is ready: an export now would remove every item from the website." }));
    var ok = el("input", { type: "checkbox", name: "confirm_export" });
    exp.appendChild(el("label", { cls: "check" }, ok, " I have checked these " + recs.length + " item" + (recs.length === 1 ? "" : "s") + " and want to sign them"));
    exp.appendChild(button("Export for publishing", function () {
      run(async function () {
        if (!app.signer) throw new Error(rec ? "the publishing key is not unlocked" : "create the publishing key first");
        if (!ok.checked) throw new Error("tick the box to confirm the export");
        var out = await NA.signing.exportPublication(app.state, app.signer);
        touch();
        var name = "stocklens-news-publication-" + out.doc.payload.sequence + ".json";
        download(out.text, name, "application/json");
        say("Downloaded " + name + " (" + out.doc.payload.count + " items, signed by " + out.doc.payload.key_id + "). Save the vault too. Open the file in the Publisher page to send it; delete it if you decide not to.");
      });
    }, null, !app.signer));
    wrap.appendChild(exp);
    wrap.appendChild(el("details", null, el("summary", { text: "Show the public records" }), el("pre", { text: JSON.stringify(recs, null, 2) })));
    return wrap;
  }

  function activityView() {
    var rows = app.state.events.slice(-300).reverse();
    return el("div", null, el("h1", { text: "Activity" }), el("table", null, el("tr", null, el("th", { text: "When" }), el("th", { text: "Action" }), el("th", { text: "Detail" })),
      rows.map(function (e) { return el("tr", null, el("td", { text: e.at }), el("td", { text: e.action }), el("td", { text: e.detail })); })));
  }

  function settingsView() {
    var dir = S.directoryOf(app.state);
    var dirIn = el("input", { type: "file", name: "directory", accept: ".json,application/json" });
    var d = el("section", { cls: "card" }, el("h2", { text: "Stock directory" }),
      el("p", { text: dir.kind === "directory" ? dir.size + " NSE symbols, built " + (dir.builtOn || "?") + "." : "Not loaded: NSE symbols cannot be verified until you load stock_directory.json." }),
      field("stock_directory.json", dirIn));
    d.appendChild(button("Load", function () {
      run(async function () {
        var f = await readFile(dirIn, 5 * 1024 * 1024);
        var doc;
        try { doc = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(f.bytes).replace(/^﻿/, "")); } catch (e) { throw new Error("not a JSON file"); }
        var parsed = NA.directory.fromDoc(doc);
        app.state.directory = { schema_version: 1, kind: "stock_directory", built_on: doc.built_on || null, symbols: doc.symbols.map(function (e) { return { symbol: e.symbol, isin: e.isin, name: e.name }; }) };
        touch(); say("Stock directory loaded: " + parsed.size + " symbols. Re-check older items by opening and saving them.");
      });
    }));
    var pw = el("section", { cls: "card" }, el("h2", { text: "Change the password" }),
      el("p", { text: "Vault files saved before the change keep the old password." }),
      field("Current password", input("old", "", "password")), field("New password", input("nw", "", "password", { autocomplete: "new-password" })),
      field("New password again", input("nw2", "", "password", { autocomplete: "new-password" })));
    pw.appendChild(button("Change password", function () {
      var v = form(pw), bad = NA.vault.passwordProblems(v.nw, v.nw2);
      wipeSecrets(pw);
      if (bad.length) { fail(bad.join(" ")); render(); return; }
      run(async function () {
        var current = app.lastSealed || await NA.vault.seal(app.key, app.state);
        app.key = await NA.vault.rewrap(v.old, app.key, v.nw, current);
        app.lastSealed = null; touch();
        say("Password changed. Use “Save vault” now; older vault files still open with the old password.");
      });
    }));
    var save = el("section", { cls: "card" }, el("h2", { text: "Saving and backups" }),
      el("p", { text: "“Save vault” downloads an encrypted file named news-admin-YYYYMMDD-HHMM.slnvault. Keep the newest one in a folder only you use; keep a few older ones (and a copy on a USB drive) as backups. To restore, open an older file." }),
      el("p", { cls: "muted", text: "The page locks itself after 15 minutes without activity. Closing the tab discards anything not saved." }));
    return el("div", null, el("h1", { text: "Settings" }), d, save, pw);
  }

  // ---------------------------------------------------------------------------------------------- render
  function render() {
    var root = clear($("app"));
    var msgs = el("div", { cls: "msgs" });
    if (app.flash) msgs.appendChild(el("p", { cls: "flash", text: app.flash }));
    if (app.error) msgs.appendChild(el("p", { cls: "error", text: readable(app.error) }));
    if (!app.key) {
      root.appendChild(msgs);
      root.appendChild(app.lockedBlob ? lockedScreen() : startScreen());
      return;
    }
    root.appendChild(el("div", { cls: "bar" }, nav(), topbar()));
    root.appendChild(msgs);
    var main = el("main");
    try {
      var it = app.itemId ? S.find(app.state, app.itemId) : null;
      if (it) main.appendChild(itemView(it));
      else if (["pending", "approved", "rejected", "published"].indexOf(app.view) >= 0) main.appendChild(listView(app.view));
      else if (app.view === "import") main.appendChild(importView());
      else if (app.view === "add") main.appendChild(addView());
      else if (app.view === "preview") main.appendChild(previewView());
      else if (app.view === "activity") main.appendChild(activityView());
      else main.appendChild(settingsView());
    } catch (e) { main.appendChild(el("p", { cls: "error", text: String(e && e.message || e) })); }
    root.appendChild(main);
  }

  document.addEventListener("DOMContentLoaded", function () {
    if (!NA.hasCrypto() || typeof CompressionStream === "undefined") {
      clear($("app")).appendChild(el("p", { cls: "error", text: "This browser cannot run the News Admin (it needs built-in encryption and compression). Use an up-to-date Microsoft Edge or Chrome." }));
      return;
    }
    render();
  });
})();
