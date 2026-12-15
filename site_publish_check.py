"""
site_publish_check.py - the safety check of "Publish website only (no data refresh)" (.github/workflows/publish_site_only.yml).

Before a website-only publish, the site folder (_site) that is about to be deployed is compared with the site that is LIVE now:

  * every file except the approved website files (index.html, books/index.html) must be served by the live site and be
    byte-identical to it (SHA-256). A data file that differs, or that the live site does not have, stops the publish;
  * nothing the live site serves may disappear: every out/*.json named by the live index.html, and every per-stock file
    out/by_symbol/<kind>/<SYMBOL>.json of a listed stock that the live site serves, must be in _site;
  * the approved website files must be exactly the checked-out repository's files;
  * the folder holds only index.html, books/ and out/ (nothing else is ever published);
  * no news: no out/news.json in _site, none served live, no news_trust.json in the repository.

It downloads only from the live website (the same files any visitor gets) and writes nothing except an optional report.
It never calls a market-data provider, never reads a secret and never changes a data file.

Exit status 0 = safe to publish; 1 = a problem was found (each one is printed); 2 = usage error.

  python site_publish_check.py --site _site --live https://getstocklens.in --repo . [--report report.md]
"""
import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ALLOWED_CHANGES = ("index.html", "books/index.html")          # the only files a website-only publish may change
SHARD_KINDS = ("fundamentals", "financial_history", "shareholding", "quarterly_results", "historical")
TOP_LEVEL = re.compile(r"^(index\.html|books/.+|out/.+)$")
OUT_REF = re.compile(r"out/([A-Za-z0-9_]+\.json)")
SYMBOL_RE = re.compile(r"^[A-Z0-9&._-]{1,30}$")
WORKERS = 3
RETRIES = 6
TIMEOUT = 60
MAX_RETRY_DELAY = 60


def sha(b):
    return hashlib.sha256(b).hexdigest()


def url_of(live, rel):
    return live.rstrip("/") + "/" + "/".join(urllib.parse.quote(p, safe="") for p in rel.split("/"))


def fetch(live, rel, head=False, opener=None):
    """(status, bytes or None). 404 is an answer; anything else that is not 200 is retried, then reported as an error status."""
    req = urllib.request.Request(url_of(live, rel), method="HEAD" if head else "GET", headers={"User-Agent": "stocklens-site-publish-check", "Cache-Control": "no-cache"})
    last = None
    for attempt in range(RETRIES):
        retry_delay = min(MAX_RETRY_DELAY, 2 ** (attempt + 1))
        try:
            with (opener or urllib.request.urlopen)(req, timeout=TIMEOUT) as r:
                return r.status, (None if head else r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return 404, None
            last = e.code
            # Respect the origin/CDN's explicit rate-limit instruction. Do not
            # turn a temporary 429 into a false "file missing" result.
            if e.code == 429:
                try:
                    retry_delay = min(MAX_RETRY_DELAY, max(1, int(e.headers.get("Retry-After", "0"))))
                except (TypeError, ValueError):
                    pass
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            last = "error: %s" % (getattr(e, "reason", None) or e)
        if attempt + 1 < RETRIES:
            time.sleep(retry_delay)
    return last, None


def site_files(site):
    out = []
    for p in sorted(Path(site).rglob("*")):
        if p.is_symlink() or p.is_file():
            out.append(p.relative_to(site).as_posix())
    return out


def directory_symbols(site):
    syms = set()
    p = Path(site) / "out" / "stock_directory.json"
    if p.is_file():
        try:
            for e in json.loads(p.read_text(encoding="utf-8")).get("symbols", []):
                s = e.get("symbol") if isinstance(e, dict) else None
                if isinstance(s, str) and SYMBOL_RE.match(s):
                    syms.add(s)
        except (ValueError, AttributeError):
            pass
    return syms


def check(site, live, repo, fetcher=fetch, workers=WORKERS):
    """Returns (problems, report_lines)."""
    site, repo = Path(site), Path(repo)
    problems, report = [], []
    if not site.is_dir():
        return ["the site folder %s does not exist" % site], report
    files = site_files(site)
    if not files:
        return ["the site folder is empty"], report

    # layout and news
    for f in files:
        if not TOP_LEVEL.match(f):
            problems.append("unexpected file in the site folder (only index.html, books/ and out/ are published): " + f)
        if (site / f).is_symlink():
            problems.append("a symbolic link is never published: " + f)
    if "out/news.json" in files:
        problems.append("out/news.json is in the site folder: a website-only publish never publishes news")
    if (repo / "news_trust.json").exists():
        problems.append("news_trust.json exists in the repository: a website-only publish runs only while news is not set up")
    for f in ALLOWED_CHANGES:
        if f not in files:
            problems.append("the website file %s is missing from the site folder" % f)
        elif not (repo / f).is_file() or (site / f).read_bytes() != (repo / f).read_bytes():
            problems.append("%s in the site folder is not the checked-out repository's file" % f)

    # every other file: byte-identical to the live site
    data = [f for f in files if f not in ALLOWED_CHANGES and not (site / f).is_symlink()]

    def one(f):
        st, body = fetcher(live, f)
        if st != 200:
            return f, "the live site does not serve it (status %s)" % st
        if sha(body) != sha((site / f).read_bytes()):
            return f, "it differs from the live file (live sha256 %s, site sha256 %s)" % (sha(body)[:12], sha((site / f).read_bytes())[:12])
        return f, None

    same = 0
    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for f, err in ex.map(one, data):
            if err:
                problems.append("%s: %s" % (f, err))
            else:
                same += 1

    # nothing the live site serves disappears
    present = set(files)
    st, live_index = fetcher(live, "index.html")
    if st != 200:
        problems.append("the live index.html could not be read (status %s)" % st)
        live_index = b""
    refs = sorted(set(OUT_REF.findall(live_index.decode("utf-8", "replace"))) | set(OUT_REF.findall((repo / "index.html").read_text(encoding="utf-8", errors="replace"))))
    probes = ["out/" + n for n in refs if "out/" + n not in present and n != "news.json"]
    syms = directory_symbols(site)
    for kind in SHARD_KINDS:
        have = {f.rsplit("/", 1)[1][:-5] for f in files if f.startswith("out/by_symbol/%s/" % kind) and f.endswith(".json")}
        probes += ["out/by_symbol/%s/%s.json" % (kind, s) for s in sorted(syms - have)]
    probes.append("out/news.json")

    def probe(f):
        return f, fetcher(live, f, head=True)[0]

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for f, st in ex.map(probe, probes):
            if f == "out/news.json":
                if st != 404:
                    problems.append("the live site answers %s for out/news.json (expected 404: no news is published)" % st)
            elif st == 200:
                problems.append("%s is served by the live site but is not in the site folder: publishing would remove it" % f)
            elif st != 404:
                problems.append("%s: the live site could not be asked whether it serves this file (status %s)" % (f, st))

    changed = [f for f in ALLOWED_CHANGES if f in present and fetcher(live, f)[1] != (site / f).read_bytes()]
    report += [
        "Live site: %s" % live,
        "Files in the site folder: %d" % len(files),
        "Byte-identical to the live site: %d of %d data and asset files" % (same, len(data)),
        "Live-only checks (files that must not disappear): %d" % len(probes),
        "Website files that will change: %s" % (", ".join(changed) or "none"),
        "Stocks in the directory: %d" % len(syms),
        "Result: %s" % ("SAFE TO PUBLISH" if not problems else "STOPPED (%d problem(s))" % len(problems)),
    ]
    return problems, report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--site", required=True)
    ap.add_argument("--live", required=True)
    ap.add_argument("--repo", default=".")
    ap.add_argument("--report")
    a = ap.parse_args(argv)
    if not re.match(r"^https://[a-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._/-]*)?$", a.live):
        print("--live must be an https address", file=sys.stderr)
        return 2
    problems, report = check(a.site, a.live, a.repo)
    for line in report:
        print(line)
    for p in problems:
        print("::error::" + p)
    if a.report:
        body = "## Website-only publish check\n\n" + "\n".join("- " + r for r in report) + "\n"
        if problems:
            body += "\n### Problems\n\n" + "\n".join("- " + p for p in problems[:200]) + ("\n- ... %d more" % (len(problems) - 200) if len(problems) > 200 else "") + "\n"
        with open(a.report, "a", encoding="utf-8") as fh:
            fh.write(body)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
