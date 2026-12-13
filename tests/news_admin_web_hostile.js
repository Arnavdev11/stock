// Hostile import files shared by tests/test_news_admin_web_security.js and news_admin_web/dev/browser_check.py.
"use strict";
const XSS = [
  "<script>window.__xss=1</script>", "<img src=x onerror=window.__xss=1>", "<svg onload=window.__xss=1>", "<iframe srcdoc='<script>parent.__xss=1</script>'></iframe>",
  "&lt;script&gt;window.__xss=1&lt;/script&gt;", "&amp;lt;script&amp;gt;window.__xss=1&amp;lt;/script&amp;gt;", "&#x3C;img src=x onerror=alert(1)&#x3E;",
  "<a href=\"javascript:alert(1)\">x</a>", "\"><script>alert(1)</script>", "<body onload=alert(1)>", "<meta http-equiv=refresh content=0;url=https://evil.example>",
  "<base href=https://evil.example/>", "<form action=https://evil.example><input name=p></form>", "<style>body{background:url(https://evil.example/x)}</style>",
  "\u202eRTL override", "<math><mi xlink:href=javascript:alert(1)>", "<details open ontoggle=alert(1)>"
];
const BAD_LINKS = ["https://evil.example/x.pdf", "https://nsearchives.nseindia.com.evil.example/x.pdf", "https://nsearchives.nseindia.com:8443/x.pdf", "javascript:alert(1)", "JaVaScRiPt:alert(1)", "java\nscript:alert(1)", "data:text/html,<script>alert(1)</script>", "vbscript:msgbox(1)",
  "http://evil.example/a.pdf", "https://evil.example/\"onmouseover=\"alert(1)", "//evil.example/x", "file:///c:/windows/win.ini", "https://user:pw@nsearchives.nseindia.com/x.pdf"];

function xssRss() {
  const esc = (s) => s.replace(/&(?!(lt|gt|amp|#x3C|#x3E);)/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  let items = "";
  XSS.forEach((p, i) => { items += `<item><title>${esc(p)} Co ${i}</title><link>${esc(BAD_LINKS[i % BAD_LINKS.length])}</link><description>LT : ${esc(p)} Award of Order</description><pubDate>11-Dec-2026 10:${String(i).padStart(2, "0")}:00</pubDate></item>`; });
  XSS.forEach((p, i) => { items += `<item><title><![CDATA[${p} Raw ${i}]]></title><link><![CDATA[${BAD_LINKS[i % BAD_LINKS.length]}]]></link><description><![CDATA[${p}]]></description><pubDate>11-Dec-2026 11:${String(i).padStart(2, "0")}:00</pubDate></item>`; });
  return `<?xml version="1.0"?><rss version="2.0"><channel><title>NSE News - Latest Announcements</title>${items}</channel></rss>`;
}
function xssHtml() {
  let rows = "";
  XSS.forEach((p, i) => { rows += `<tr><td>LT</td><td>${p} Co</td><td>${p} Receipt of Order</td><td>${p}</td><td>11-Dec-2026 12:${String(i).padStart(2, "0")}:00</td><td><a href="${BAD_LINKS[i % BAD_LINKS.length].replace(/"/g, "&quot;")}">PDF</a></td></tr>`; });
  return `<!DOCTYPE html><html><head><script>window.__xss=1</script></head><body onload="window.__xss=1"><p>National Stock Exchange</p>
    <table><tr><th>SYMBOL</th><th>COMPANY NAME</th><th>SUBJECT</th><th>DETAILS</th><th>BROADCAST DATE/TIME</th><th>ATTACHMENT</th></tr>${rows}</table></body></html>`;
}
module.exports = { XSS, BAD_LINKS, xssRss, xssHtml };
if (require.main === module && process.argv[2]) {
  // node tests/news_admin_web_hostile.js OUTDIR  -> writes xss_feed.xml and xss_page.html
  const fs = require("fs"), path = require("path"), out = process.argv[2];
  fs.writeFileSync(path.join(out, "xss_feed.xml"), xssRss());
  fs.writeFileSync(path.join(out, "xss_page.html"), xssHtml());
}
