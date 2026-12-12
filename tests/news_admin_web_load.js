// Loads the News Admin core logic for the Node.js tests.
//   default:                 news_admin_web/src/core.js (the source)
//   NA_HTML=<path to .html>: the inline script of a BUILT page (e.g. the delivered StockLensNewsAdmin-Final.html), run in an
//                            the test process with minimal window/document stubs, so the tests exercise the exact shipped code.
"use strict";
const fs = require("fs"), path = require("path"), vm = require("vm");
const crypto = require("crypto");
let cached = null;
module.exports = function loadNA() {
  if (cached) return cached;
  const html = process.env.NA_HTML;
  if (!html) { cached = require(path.join(__dirname, "..", "news_admin_web", "src", "core.js")); return cached; }
  const page = fs.readFileSync(html, "utf8");
  const scripts = [...page.matchAll(/<script>([\s\S]*?)<\/script>/g)];
  if (scripts.length !== 1) throw new Error("expected exactly one inline script in " + html);
  const noop = () => {};
  const documentStub = { addEventListener: noop, removeEventListener: noop, getElementById: () => null, querySelectorAll: () => [],
    createElement: () => ({ setAttribute: noop, appendChild: noop, addEventListener: noop }), body: { appendChild: noop, removeChild: noop, classList: { add: noop, remove: noop } } };
  // run in this context (same Array/Object as the tests, so deep equality works) with window/document stubs
  globalThis.document = documentStub;
  globalThis.window = globalThis;
  globalThis.confirm = () => false;
  if (typeof globalThis.addEventListener !== "function") globalThis.addEventListener = noop;
  delete globalThis.NA;
  vm.runInThisContext(scripts[0][1], { filename: path.basename(html) });
  const ctx = globalThis;
  if (!ctx.NA || !ctx.NA.vault || !ctx.NA.feeds) throw new Error("the page's script did not define NA");
  cached = ctx.NA;
  return cached;
};
