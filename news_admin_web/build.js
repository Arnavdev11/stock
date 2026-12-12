#!/usr/bin/env node
/*
 * Build the single offline HTML file: news_admin_web/StockLensNewsAdmin.html
 *   node news_admin_web/build.js          (writes the file)
 *   node news_admin_web/build.js --check  (exit 1 if the committed file differs from a fresh build)
 * The CSS and JavaScript are inlined; the Content-Security-Policy allows exactly those two blocks (by SHA-256) and nothing else:
 * no connections, no other scripts, styles, images, frames, forms or workers.
 */
"use strict";
const fs = require("fs"), path = require("path"), crypto = require("crypto");
const here = __dirname, src = path.join(here, "src");
const NA = require(path.join(src, "core.js"));
const read = (f) => fs.readFileSync(path.join(src, f), "utf8").replace(/\r\n/g, "\n");
function build() {
  const css = read("app.css");
  const js = "\n" + read("core.js") + "\n" + read("ui.js") + "\n";
  if (/<\/script/i.test(js) || /<\/style/i.test(css)) throw new Error("source contains a closing tag");
  const h = (s) => "'sha256-" + crypto.createHash("sha256").update(s, "utf8").digest("base64") + "'";
  const csp = ["default-src 'none'", "script-src " + h(js), "style-src " + h(css), "img-src 'none'", "font-src 'none'", "connect-src 'none'",
    "media-src 'none'", "object-src 'none'", "frame-src 'none'", "child-src 'none'", "worker-src 'none'", "manifest-src 'none'",
    "form-action 'none'", "base-uri 'none'"].join("; ");
  return read("template.html").replace("__CSP__", csp).replace("__VERSION__", NA.VERSION).replace("__CSS__", () => css).replace("__JS__", () => js);
}
const out = path.join(here, "StockLensNewsAdmin.html");
const html = build();
if (process.argv.includes("--check")) {
  const cur = fs.existsSync(out) ? fs.readFileSync(out, "utf8") : "";
  if (cur !== html) { console.error("StockLensNewsAdmin.html is out of date: run node news_admin_web/build.js"); process.exit(1); }
  console.log("up to date");
} else {
  fs.writeFileSync(out, html);
  console.log(out, crypto.createHash("sha256").update(html, "utf8").digest("hex"));
}
module.exports = { build };
