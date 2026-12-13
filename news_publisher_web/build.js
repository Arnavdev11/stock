#!/usr/bin/env node
/*
 * Build the single-file Publisher page: news_publisher_web/StockLensNewsPublisher.html
 *   node news_publisher_web/build.js                     (writes the file)
 *   node news_publisher_web/build.js --check             (exit 1 if the committed file differs from a fresh build)
 *   node news_publisher_web/build.js --pin-key <base64>  (optional: accept exports signed by this public key only)
 * The page holds the News Admin's validation rules (news_admin_web/src/core.js) and the Publisher's own code. Its Content-Security-
 * Policy allows exactly those inline blocks (by SHA-256) and connections to https://api.github.com only.
 */
"use strict";
const fs = require("fs"), path = require("path"), crypto = require("crypto");
const here = __dirname, src = path.join(here, "src"), core = path.join(here, "..", "news_admin_web", "src", "core.js");
const read = (f) => fs.readFileSync(f, "utf8").replace(/\r\n/g, "\n");
function build(pinKey) {
  let pub = read(path.join(src, "publisher.js"));
  if (pinKey) {
    if (!/^[A-Za-z0-9+/]{122}==$/.test(pinKey)) throw new Error("--pin-key must be the public key from news_trust.json (124 base64 characters)");
    pub = pub.replace('NP.PINNED_PUBLIC_KEY = "";', 'NP.PINNED_PUBLIC_KEY = "' + pinKey + '";');
  }
  const NP = require(path.join(src, "publisher.js"));
  const css = read(path.join(src, "app.css"));
  const js = "\n" + read(core) + "\n" + pub + "\n" + read(path.join(src, "ui.js")) + "\n";
  if (/<\/script/i.test(js) || /<\/style/i.test(css)) throw new Error("source contains a closing tag");
  const h = (s) => "'sha256-" + crypto.createHash("sha256").update(s, "utf8").digest("base64") + "'";
  const csp = ["default-src 'none'", "script-src " + h(js), "style-src " + h(css), "img-src 'none'", "font-src 'none'", "connect-src https://api.github.com",
    "media-src 'none'", "object-src 'none'", "frame-src 'none'", "child-src 'none'", "worker-src 'none'", "manifest-src 'none'",
    "form-action 'none'", "base-uri 'none'"].join("; ");
  return read(path.join(src, "template.html")).replace("__CSP__", csp).replace("__VERSION__", NP.VERSION).replace("__CSS__", () => css).replace("__JS__", () => js);
}
if (require.main === module) {
  const i = process.argv.indexOf("--pin-key"), pin = i > 0 ? process.argv[i + 1] : "";
  const out = path.join(here, pin ? "StockLensNewsPublisher-pinned.html" : "StockLensNewsPublisher.html");
  global.NA = require(core);
  const html = build(pin);
  if (process.argv.includes("--check")) {
    const cur = fs.existsSync(out) ? fs.readFileSync(out, "utf8") : "";
    if (cur !== html) { console.error(path.basename(out) + " is out of date: run node news_publisher_web/build.js"); process.exit(1); }
    console.log("up to date");
  } else {
    fs.writeFileSync(out, html);
    console.log(out, crypto.createHash("sha256").update(html, "utf8").digest("hex"));
  }
}
module.exports = { build };
