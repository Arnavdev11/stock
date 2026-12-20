"""
Tests of "Publish website only (no data refresh)": .github/workflows/publish_site_only.yml and site_publish_check.py.
  * the workflow: started only by hand on main with the confirmation text; no secret, no provider, no updater, no cache save, no push;
    the "Build site folder" step is byte-identical to the one of update.yml; news stays off; the same concurrency group as update.yml;
  * the check, against a local stand-in for the live site: an identical site passes; any data difference, a file the live site does
    not have, a file that would disappear, a news file, a changed website file that is not the repository's, a stray file, or a
    live site that cannot be read all stop the publish.
Run: python -m unittest test_publish_site_only
"""
import contextlib
import functools
import hashlib
import http.server
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

import yaml

import site_publish_check as C

ROOT = Path(__file__).parent
WF_PATH = ROOT / ".github" / "workflows" / "publish_site_only.yml"
WF_TEXT = WF_PATH.read_text(encoding="utf-8")
WF = yaml.safe_load(WF_TEXT)
UPDATE_TEXT = (ROOT / ".github" / "workflows" / "update.yml").read_text(encoding="utf-8")


def block(text, name):
    i = text.index("      - name: %s\n" % name)
    return text[i:text.index("\n\n", i)]


class Workflow(unittest.TestCase):
    def test_started_only_by_hand_on_main_with_the_confirmation(self):
        on = WF.get(True) or WF.get("on")
        self.assertEqual(list(on), ["workflow_dispatch"])                 # no schedule, no push, no pull_request
        self.assertTrue(on["workflow_dispatch"]["inputs"]["confirm"]["required"])
        self.assertEqual(WF["jobs"]["build"]["if"], "${{ github.ref == 'refs/heads/main' && inputs.confirm == 'PUBLISH-WEBSITE-ONLY' }}")
        self.assertEqual(WF["jobs"]["deploy"]["needs"], "build")           # nothing deploys unless every build step (and the check) passed
        self.assertNotIn("if", WF["jobs"]["deploy"])                       # no always(): a failed or skipped build never deploys

    def test_permissions_are_the_minimum(self):
        self.assertEqual(WF["permissions"], {"contents": "read"})
        self.assertEqual(WF["jobs"]["deploy"]["permissions"], {"pages": "write", "id-token": "write"})
        self.assertNotIn("permissions", WF["jobs"]["build"])
        self.assertEqual(WF["concurrency"], {"group": "stocklens-ledger", "cancel-in-progress": False})
        self.assertIn("  group: stocklens-ledger\n  cancel-in-progress: false\n", UPDATE_TEXT)   # the same group as update.yml

    def test_no_secret_no_provider_no_updater_no_write(self):
        for needle in ("secrets.", "UPSTOX", "upstox", "_updater.py", "pip install", "actions/cache@", "cache/save", "git push", "git commit",
                       "contents: write", "curl", "wget", "nseindia", "bseindia", "NEWS_REPO_DEPLOY_KEY", "news_step.sh", "stocklens-news"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, WF_TEXT)
        runs = [s.get("run", "") for s in WF["jobs"]["build"]["steps"]]
        pythons = sorted({w for r in runs for w in r.split() if w.endswith(".py")})
        self.assertEqual(pythons, ["sensex_publish.py", "site_publish_check.py"])       # the publish guard of update.yml and the check, nothing else
        uses = sorted(s["uses"] for j in WF["jobs"].values() for s in j["steps"] if "uses" in s)
        self.assertEqual(uses, ["actions/cache/restore@v4", "actions/checkout@v4", "actions/checkout@v4", "actions/deploy-pages@v4", "actions/setup-python@v5", "actions/upload-pages-artifact@v3"])
        for s in WF["jobs"]["build"]["steps"]:
            if s.get("uses") == "actions/checkout@v4":
                self.assertIs(s["with"]["persist-credentials"], False)
            if s.get("uses") == "actions/cache/restore@v4":
                self.assertTrue(s["with"]["fail-on-cache-miss"])
                self.assertEqual(s["with"]["restore-keys"], "nse-data-")
                self.assertNotIn("lookup-only", s["with"])

    def test_the_site_is_built_exactly_like_update_yml(self):
        self.assertEqual(block(WF_TEXT, "Build site folder"), block(UPDATE_TEXT, "Build site folder"))
        names = [s.get("name") or s.get("uses") for s in WF["jobs"]["build"]["steps"]]
        i = names.index("Build site folder")
        self.assertEqual(names[i + 1], "Compare with the live site (stops on any data difference)")
        self.assertEqual(names[i + 2], "Upload Pages artifact")                       # the check sits between the build and the upload
        self.assertEqual(names[-1], "Upload Pages artifact")
        check = WF["jobs"]["build"]["steps"][i + 1]
        self.assertNotIn("continue-on-error", check)
        self.assertIn("python site_publish_check.py --site _site --live https://getstocklens.in --repo .", check["run"])
        self.assertTrue(all("continue-on-error" not in s for s in WF["jobs"]["build"]["steps"]))

    def test_news_stays_off(self):
        self.assertNotIn('NEWS_PUBLIC_DISPLAY_APPROVED: "true"', WF_TEXT)
        self.assertNotIn("NEWS_PUBLIC_DISPLAY_APPROVED: ", WF_TEXT.replace("'NEWS_PUBLIC_DISPLAY_APPROVED: *\"?[A-Za-z]*\"?'", "").replace('NEWS_PUBLIC_DISPLAY_APPROVED: "false"$', ""))
        gate = WF["jobs"]["build"]["steps"][1]
        self.assertEqual(gate["name"], "Check that news is not set up and the display gate is closed")
        self.assertIn("if [ -f news_trust.json ]", gate["run"])
        self.assertFalse((ROOT / "news_trust.json").exists())
        for wf in ("update.yml", "market_data.yml"):
            t = (ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8")
            self.assertIn('NEWS_PUBLIC_DISPLAY_APPROVED: "false"', t)  # legacy publisher remains closed
            self.assertEqual(t.count('NEWS_PUBLIC_DISPLAY_APPROVED: "true"'), 1)
            step_name = "- name: News editions - fetch, verify and decide"
            start = t.index(step_name)
            end = t.find("\n      - name:", start + len(step_name))
            feed_step = t[start:] if end < 0 else t[start:end]
            self.assertIn('NEWS_PUBLIC_DISPLAY_APPROVED: "true"', feed_step)

    def test_the_other_workflows_are_unchanged_by_this_one(self):
        # this workflow only adds itself: update.yml and market_data.yml keep their triggers (no new schedule, nothing calls this workflow)
        for wf in os.listdir(ROOT / ".github" / "workflows"):
            if wf != "publish_site_only.yml":
                self.assertNotIn("publish_site_only", (ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- the check, against a local stand-in for the live site
class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


class QuietServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):     # the https-to-http test resets connections on purpose
        pass


@contextlib.contextmanager
def serve(folder):
    srv = QuietServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder)))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield "http://127.0.0.1:%d" % srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()


def write(base, rel, data):
    p = Path(base) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


OLD_INDEX = '<html>old <script>fetch("out/fundamentals.json");fetch("out/historical.json");fetch("out/scans.json");fetch("out/news.json")</script></html>'
NEW_INDEX = '<html>new <script>fetch("out/fundamentals.json");fetch("out/historical.json");fetch("out/scans.json");fetch("out/news.json")</script></html>'
DIRECTORY = json.dumps({"symbols": [{"symbol": "TCS"}, {"symbol": "M&M"}, {"symbol": "INFY"}]})


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.live, self.site, self.repo = self.tmp / "live", self.tmp / "site", self.tmp / "repo"
        files = {"out/fundamentals.json": '{"a":1}', "out/historical.json": '{"h":[1,2]}', "out/scans.json": "[]", "out/stock_directory.json": DIRECTORY,
                 "books/books.css": "b{}", "books/img/cover.svg": "<svg/>"}
        for k in C.SHARD_KINDS:
            for s in ("TCS", "M&M", "INFY"):
                files["out/by_symbol/%s/%s.json" % (k, s)] = '{"%s":"%s"}' % (k, s)
        for rel, data in files.items():
            write(self.live, rel, data)
            write(self.site, rel, data)
        write(self.live, "index.html", OLD_INDEX)
        write(self.live, "books/index.html", "<p>old books</p>")
        for base in (self.site, self.repo):
            write(base, "index.html", NEW_INDEX)
            write(base, "books/index.html", "<p>new books</p>")
        self.addCleanup(shutil.rmtree, self.tmp)

    def run_check(self):
        with serve(self.live) as url:
            return C.check(self.site, url, self.repo, workers=4)

    def assertStops(self, fragment):
        problems, report = self.run_check()
        self.assertTrue(any(fragment in p for p in problems), problems)
        self.assertIn("STOPPED", report[-1])

    def test_an_identical_site_with_new_website_files_passes(self):
        problems, report = self.run_check()
        self.assertEqual(problems, [])
        self.assertIn("Result: SAFE TO PUBLISH", report)
        self.assertIn("Website files that will change: index.html, books/index.html", report)
        n = len(list(p for p in self.site.rglob("*") if p.is_file())) - 2
        self.assertIn("Byte-identical to the live site: %d of %d data and asset files" % (n, n), report)

    def test_one_changed_byte_in_market_data_stops(self):
        write(self.site, "out/fundamentals.json", '{"a":2}')
        self.assertStops("out/fundamentals.json: it differs from the live file")

    def test_a_changed_shard_stops(self):
        write(self.site, "out/by_symbol/historical/M&M.json", "{}")
        self.assertStops("out/by_symbol/historical/M&M.json: it differs from the live file")

    def test_a_new_data_file_stops(self):
        write(self.site, "out/market_breadth.json", "{}")
        self.assertStops("out/market_breadth.json: the live site does not serve it (status 404)")

    def test_a_live_top_level_file_that_would_disappear_stops(self):
        (self.site / "out" / "scans.json").unlink()
        self.assertStops("out/scans.json is served by the live site but is not in the site folder")

    def test_a_live_shard_that_would_disappear_stops(self):
        (self.site / "out" / "by_symbol" / "shareholding" / "INFY.json").unlink()
        self.assertStops("out/by_symbol/shareholding/INFY.json is served by the live site but is not in the site folder")

    def test_a_shard_missing_on_both_sides_is_fine(self):
        for base in (self.site, self.live):
            (base / "out" / "by_symbol" / "quarterly_results" / "TCS.json").unlink()
        self.assertEqual(self.run_check()[0], [])

    def test_news_in_the_site_stops(self):
        write(self.site, "out/news.json", "{}")
        self.assertStops("out/news.json is in the site folder")

    def test_news_served_live_stops(self):
        write(self.live, "out/news.json", "{}")
        self.assertStops("the live site answers 200 for out/news.json")

    def test_a_trust_file_in_the_repository_stops(self):
        write(self.repo, "news_trust.json", "{}")
        self.assertStops("news_trust.json exists in the repository")

    def test_website_files_must_be_the_repository_files(self):
        write(self.site, "index.html", NEW_INDEX + "<!-- extra -->")
        self.assertStops("index.html in the site folder is not the checked-out repository's file")
        write(self.site, "index.html", NEW_INDEX)
        (self.site / "books" / "index.html").unlink()
        self.assertStops("the website file books/index.html is missing")

    def test_a_changed_books_asset_stops(self):
        write(self.site, "books/books.css", "b{color:red}")
        self.assertStops("books/books.css: it differs from the live file")

    def test_a_stray_file_stops(self):
        write(self.site, "secrets.txt", "x")
        self.assertStops("unexpected file in the site folder")

    def test_a_symbolic_link_stops(self):
        os.symlink(self.site / "out" / "scans.json", self.site / "out" / "link.json")
        self.assertStops("a symbolic link is never published: out/link.json")

    def test_an_unreachable_live_site_stops(self):
        C_RETRIES, C.RETRIES = C.RETRIES, 1
        self.addCleanup(setattr, C, "RETRIES", C_RETRIES)
        problems, report = C.check(self.site, "http://127.0.0.1:9", self.repo, workers=4)
        self.assertTrue(problems)
        self.assertTrue(any("could not be read" in p for p in problems), problems[:3])
        self.assertIn("STOPPED", report[-1])

    def test_a_server_error_is_retried_then_stops(self):
        calls = []

        def fetcher(live, rel, head=False):
            calls.append(rel)
            if rel == "out/historical.json":
                return 503, None
            p = self.live / rel
            return (200, None if head else p.read_bytes()) if p.is_file() else (404, None)

        problems, _ = C.check(self.site, "https://example.invalid", self.repo, fetcher=fetcher, workers=1)
        self.assertEqual(problems, ["out/historical.json: the live site does not serve it (status 503)"])

    def test_rate_limit_is_retried_and_retry_after_is_respected(self):
        calls, sleeps = [], []
        headers = {"Retry-After": "7"}

        def opener(req, timeout):
            calls.append(req.full_url)
            if len(calls) == 1:
                raise __import__("urllib.error", fromlist=["HTTPError"]).HTTPError(
                    req.full_url, 429, "Too Many Requests", headers, None
                )
            class Response:
                status = 200
                def __enter__(self): return self
                def __exit__(self, *args): return False
                def read(self): return b"{}"
            return Response()

        original_sleep = C.time.sleep
        C.time.sleep = sleeps.append
        try:
            status, body = C.fetch("https://example.invalid", "out/test.json", opener=opener)
        finally:
            C.time.sleep = original_sleep
        self.assertEqual(status, 200)
        self.assertEqual(body, b"{}")
        self.assertEqual(len(calls), 2)
        self.assertEqual(sleeps, [7])

    def test_live_check_uses_low_default_concurrency(self):
        self.assertLessEqual(C.WORKERS, 3)

    def test_urls_are_quoted(self):
        self.assertEqual(C.url_of("https://getstocklens.in/", "out/by_symbol/historical/M&M.json"), "https://getstocklens.in/out/by_symbol/historical/M%26M.json")

    def test_the_command_line_and_report(self):
        rep = self.tmp / "summary.md"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(C.main(["--site", str(self.site), "--live", "http://x.example", "--repo", str(self.repo)]), 2)   # https only
            C_RETRIES, C.RETRIES = C.RETRIES, 1
            try:
                with serve(self.live) as url:    # a plain-http stand-in asked over https: every request fails, so the publish stops
                    self.assertEqual(C.main(["--site", str(self.site), "--live", url.replace("http://", "https://"), "--repo", str(self.repo), "--report", str(rep)]), 1)
            finally:
                C.RETRIES = C_RETRIES
        text = rep.read_text(encoding="utf-8")
        self.assertIn("## Website-only publish check", text)
        self.assertIn("Result: STOPPED", text)
        self.assertIn("### Problems", text)

    def test_the_check_reads_no_secret_and_writes_nothing_but_the_report(self):
        src = (ROOT / "site_publish_check.py").read_text(encoding="utf-8")
        for needle in ("os.environ", "getenv", "TOKEN", "upstox", "subprocess", "write_text", "unlink", "rmtree", "shutil"):
            self.assertNotIn(needle, src)
        self.assertEqual(src.count('open(a.report, "a"'), 1)
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.site.rglob("*") if p.is_file()}
        self.run_check()
        self.assertEqual(before, {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.site.rglob("*") if p.is_file()})


if __name__ == "__main__":
    unittest.main()
