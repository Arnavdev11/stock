/*
 * StockLens News Publisher - user interface. Text only (createElement + textContent). The token lives in one variable inside
 * this closure: never in the page, in storage, in cookies, in a file or in the address bar. It is cleared after every publish
 * attempt, after 5 minutes without activity, when another export is loaded, on "Forget the token" and when the page closes.
 */
(function () {
  "use strict";
  var NA = window.NA, NP = window.NP, P = NA.publication, DT = NA.dates;
  var token = null, idle = null;
  var app = { text: null, doc: null, file: "", problems: [], target: null, remote: null, plan: null, ticks: {}, result: null, flash: "", error: "", busy: false };

  function el(tag, attrs) {
    var e = document.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === "text") e.textContent = v;
      else if (k === "cls") e.className = v;
      else if (k === "on") Object.keys(v).forEach(function (ev) { e.addEventListener(ev, v[ev]); });
      else if (k === "checked") e.checked = !!v;
      else e.setAttribute(k, v === true ? "" : String(v));
    });
    for (var i = 2; i < arguments.length; i++) {
      var c = arguments[i];
      if (c === null || c === undefined || c === false) continue;
      (Array.isArray(c) ? c : [c]).forEach(function (x) { if (x) e.appendChild(typeof x === "string" ? document.createTextNode(x) : x); });
    }
    return e;
  }
  function $(id) { return document.getElementById(id); }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); return n; }
  function button(text, fn, cls, disabled) { return el("button", { type: "button", cls: cls || null, disabled: !!disabled, on: { click: fn } }, text); }
  function badge(cls, text) { return el("span", { cls: "badge " + cls, text: text }); }
  var STREAM = { corporate_announcements: "Corporate Announcements", business_market_headlines: "Business & Market Headlines" };

  function forget(why) { token = null; clearTimeout(idle); app.target = null; app.remote = null; app.plan = null; app.ticks = {}; if (why) app.flash = why; }
  function touchIdle() { if (!token) return; clearTimeout(idle); idle = setTimeout(function () { forget("The token was forgotten after 5 minutes without activity."); render(); }, NP.IDLE_MS); }
  ["mousedown", "keydown", "touchstart"].forEach(function (ev) { document.addEventListener(ev, touchIdle, { passive: true }); });
  window.addEventListener("pagehide", function () { token = null; });
  window.addEventListener("beforeunload", function () { token = null; });
  async function run(fn) {
    if (app.busy) return;
    app.busy = true; app.error = ""; document.body.classList.add("busy"); render();
    try { await fn(); } catch (e) { app.error = String(e && e.message || e); app.flash = ""; }
    finally { app.busy = false; document.body.classList.remove("busy"); render(); }
  }
  var client = NP.client(function (u, o) { return window.fetch(u, o); }, function () { return token; });

  function itemCard(r, extra) {
    return el("article", { cls: "card item" }, el("div", { cls: "meta" }, badge("stream", STREAM[r.stream]), extra || null),
      el("h3", { text: r.headline }), el("p", { cls: "summary", text: r.summary }),
      el("div", { cls: "meta", text: (r.symbol ? r.symbol + " · " + r.company : "Market-wide") + " · " + DT.pretty(r.published_at) + " · " + r.source_name }),
      el("div", { cls: "chips" }, r.categories.map(function (c) { return el("span", { cls: "chip", text: c }); })),
      el("div", { cls: "muted wrap small", text: r.url }));
  }

  function loadCard() {
    var fileIn = el("input", { type: "file", name: "export", accept: ".json,application/json" });
    var c = el("section", { cls: "card" }, el("h2", { text: "1. Choose the export file" }),
      el("p", { text: "Choose the stocklens-news-publication-….json file downloaded from the News Admin (Publishing → Export for publishing). It is checked on this computer: format, every field, the signature and its age." }),
      el("label", null, el("span", { cls: "lab", text: "Export file" }), fileIn));
    c.appendChild(button("Check the file", function () {
      run(async function () {
        var f = fileIn.files && fileIn.files[0];
        if (!f) throw new Error("Choose a file first.");
        if (f.size > P.MAX_BYTES) throw new Error("The file is larger than " + P.MAX_BYTES + " bytes.");
        var text;
        try { text = new TextDecoder("utf-8", { fatal: true }).decode(await f.arrayBuffer()); } catch (e) { throw new Error("The file is not UTF-8 text."); }
        forget("");
        app.result = null;
        var res = await NP.loadExport(text);
        app.file = f.name; app.problems = res.problems; app.doc = res.doc; app.text = res.doc ? text : null;
        app.flash = res.doc ? "The file is valid and its signature checks." : "";
      });
    }));
    return c;
  }
  function exportSummary() {
    var d = app.doc, pl = d.payload, dup = P.possibleDuplicates(pl.items);
    var s = el("section", { cls: "card" }, el("h2", { text: "The export" }),
      el("p", null, "Signed by key ", el("code", { text: pl.key_id }), ". Check that the News Admin shows the same key id."),
      el("p", { text: "Publication number " + pl.sequence + " · exported " + DT.pretty(pl.exported_at.slice(0, 16)) + " · " + pl.count + " item" + (pl.count === 1 ? "" : "s") + " · file " + app.file }),
      NP.PINNED_PUBLIC_KEY ? el("p", { cls: "muted", text: "This page accepts only the pinned key." }) : el("p", { cls: "muted", text: "This page checks that the file was not changed after signing. The website will also check the key against its own trusted copy." }));
    if (dup.length) s.appendChild(el("div", { cls: "box warnings" }, el("h3", { text: "Possible duplicates in this export" }), el("ul", null, dup.map(function (x) { return el("li", { text: x.a.headline + " ↔ " + x.b.headline + " (" + x.reason.replace(/_/g, " ") + ")" }); }))));
    s.appendChild(el("details", null, el("summary", { text: "Show all " + pl.count + " items" }), pl.items.map(function (r) { return itemCard(r); })));
    return s;
  }
  function connectCard() {
    var tok = el("input", { type: "password", name: "token", autocomplete: "off", spellcheck: "false" });
    var c = el("section", { cls: "card" }, el("h2", { text: "2. Connect to GitHub" }),
      el("p", { text: "Paste a fine-grained personal access token limited to " + NP.FULL_NAME + " with Contents: Read and write (nothing else). It is kept in this page's memory only and forgotten after publishing." }),
      el("p", { cls: "muted", text: "Target: " + NP.FULL_NAME + " · branch " + NP.TARGET.branch + " · file " + NP.TARGET.path + " (fixed)." }),
      el("label", null, el("span", { cls: "lab", text: "Token" }), tok));
    c.appendChild(button("Check the repository", function () {
      var t = tok.value; tok.value = "";
      var bad = NP.tokenProblem(t);
      if (bad) { t = null; app.error = bad; render(); return; }
      token = t; t = null; touchIdle();
      run(async function () {
        try {
          app.target = await NP.checkTarget(client);
          app.remote = await NP.readRemote(client, app.doc.public_key);
          app.plan = NP.plan(app.doc, app.remote); app.ticks = {};
          app.flash = "Connected to " + app.target.full_name + " (private). Review the changes below.";
        } catch (e) { forget(""); throw e; }
      });
    }));
    return c;
  }
  function planCard() {
    var pl = app.plan, d = pl.diff, s = el("section", { cls: "card" }, el("h2", { text: "3. Review and publish" }));
    s.appendChild(el("p", { text: app.remote.exists ? (app.remote.doc ? "On GitHub now: publication " + app.remote.doc.payload.sequence + " with " + app.remote.doc.payload.count + " items." : "On GitHub now: a file that is not a valid publication.") : "Nothing has been published yet (first publication)." }));
    s.appendChild(el("p", null, badge("clear", d.added.length + " new"), badge("review", d.changed.length + " changed"), badge("blocked", d.removed.length + " removed"), badge("muted", d.unchanged.length + " unchanged")));
    if (pl.blocked) { s.appendChild(el("p", { cls: "error", text: pl.blocked })); return s; }
    if (d.added.length) s.appendChild(el("div", null, el("h3", { text: "New" }), d.added.map(function (r) { return itemCard(r, badge("clear", "New")); })));
    if (d.changed.length) s.appendChild(el("div", null, el("h3", { text: "Changed" }), d.changed.map(function (x) {
      var fields = Object.keys(x.after).filter(function (k) { return P.canonical(x.after[k]) !== P.canonical(x.before[k]); });
      return itemCard(x.after, badge("review", "Changed: " + fields.join(", ")));
    })));
    if (d.removed.length) s.appendChild(el("div", null, el("h3", { text: "Removed from the website" }), d.removed.map(function (r) { return itemCard(r, badge("blocked", "Removed")); })));
    if (pl.duplicates.length) s.appendChild(el("div", { cls: "box warnings" }, el("h3", { text: "Possible duplicates" }), el("ul", null, pl.duplicates.map(function (x) { return el("li", { text: x.a.headline + " ↔ " + x.b.headline + " (" + x.reason.replace(/_/g, " ") + ")" }); }))));
    var box = el("div", { cls: "box" });
    pl.needs.forEach(function (n) {
      box.appendChild(el("label", { cls: "check" }, el("input", { type: "checkbox", name: "tick_" + n.id, checked: app.ticks[n.id] === true, on: { change: function (e) { app.ticks[n.id] = e.target.checked; render(); } } }), " " + n.text));
    });
    s.appendChild(box);
    var missing = NP.unconfirmed(pl, app.ticks).length;
    s.appendChild(button("Publish to Website", function () {
      run(async function () {
        try {
          app.result = await NP.publish(client, app.text, app.doc, pl, app.ticks);
          app.flash = app.result.verified ? "Published and read back from GitHub: identical." : "Published, but reading it back did not match. Check the repository.";
        } finally { forget(""); }
      });
    }, null, missing > 0 || !token));
    s.appendChild(button("Forget the token", function () { forget("Token forgotten."); render(); }, "ghost"));
    return s;
  }
  function resultCard() {
    var r = app.result;
    return el("section", { cls: "card" }, el("h2", { text: "Published" }),
      el("p", null, "Commit ", el("code", { text: r.commit }), r.verified ? " · read back: identical" : " · read back: NOT identical"),
      r.url ? el("p", null, el("a", { href: r.url, target: "_blank", rel: "noopener noreferrer", text: "Open the commit on GitHub" })) : null,
      el("p", { cls: "muted", text: "The token has been forgotten. The website shows the news only after its own build has checked the signature and the publication number, and only once you switch its display on." }));
  }
  function render() {
    var root = clear($("app"));
    if (app.flash) root.appendChild(el("p", { cls: "flash", text: app.flash }));
    if (app.error) root.appendChild(el("p", { cls: "error", text: app.error }));
    root.appendChild(el("p", { cls: token ? "notice" : "muted", text: token ? "A token is held in memory (forgotten after 5 minutes idle)." : "No token is held." }));
    root.appendChild(loadCard());
    if (app.problems.length) root.appendChild(el("div", { cls: "box problems" }, el("h3", { text: "This file cannot be published" }), el("ul", null, app.problems.map(function (p) { return el("li", { text: p }); }))));
    if (app.doc) {
      root.appendChild(exportSummary());
      if (app.result) root.appendChild(resultCard());
      else if (app.plan && token) root.appendChild(planCard());
      else root.appendChild(connectCard());
    }
  }
  document.addEventListener("DOMContentLoaded", function () {
    if (!NA.hasCrypto() || typeof window.fetch !== "function") { clear($("app")).appendChild(el("p", { cls: "error", text: "This browser cannot run the Publisher. Use an up-to-date Microsoft Edge or Chrome." })); return; }
    render();
  });
})();
