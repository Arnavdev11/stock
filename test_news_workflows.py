"""
The website build's news step (R3 option A): only update.yml may accept a new publication; market_data.yml only carries the anchored,
verified publication forward. Checks the two production workflows' structure, and runs news_publisher_web/ci/news_step.sh end to end
against a local-only HTTP server on 127.0.0.1 standing in for the published site (no external network). The script tests need Node.js
18+ (to make signed fixtures with the News Admin's own WebCrypto code) and bash; they are skipped without them.
"""
import datetime as dt
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

import yaml

from news_admin import publication as PB

ROOT = os.path.dirname(os.path.abspath(__file__))
WF = os.path.join(ROOT, ".github", "workflows")
SCRIPT = os.path.join(ROOT, "news_publisher_web", "ci", "news_step.sh")
NODE, BASH = shutil.which("node"), shutil.which("bash")
TEST_KEY_IDS = {"k_b23562049910c864"}          # the owner's Edge-test key (test vault): never allowed in production


def load(name):
    with open(os.path.join(WF, name), encoding="utf-8") as f:
        text = f.read()
    return text, yaml.safe_load(text)


def steps(doc):
    return doc["jobs"]["build"]["steps"]


def by_name(doc, prefix):
    return [s for s in steps(doc) if str(s.get("name", "")).startswith(prefix)]


class WorkflowStructure(unittest.TestCase):
    def setUp(self):
        self.upd_text, self.upd = load("update.yml")
        self.mkt_text, self.mkt = load("market_data.yml")

    def order(self, doc):
        names = [s.get("name") for s in steps(doc)]
        return names.index("Build site folder"), names.index("Upload Pages artifact"), names

    def test_news_steps_sit_between_build_site_folder_and_the_upload_in_both(self):
        for doc in (self.upd, self.mkt):
            b, u, names = self.order(doc)
            news = [i for i, n in enumerate(names) if str(n).startswith("News - ")]
            self.assertTrue(news and all(b < i < u for i in news), names)
            for s in steps(doc)[b + 1:u]:
                if str(s.get("name", "")).startswith("News editions - "):      # the editions feed has its own gate (news_feed_trust.json); see NewsEditionsWiring
                    self.assertEqual(s.get("if", "").split(" &&")[0], "hashFiles('news_feed_trust.json') != ''", s.get("name"))
                elif s.get("id") != "news":
                    self.assertEqual(s.get("if", "").split(" &&")[0], "steps.news.outputs.enabled == 'true'", s.get("name"))

    def test_news_is_dormant_without_the_trust_file(self):
        for doc in (self.upd, self.mkt):
            gate = by_name(doc, "News - is it set up?")[0]
            self.assertIn("if [ -f news_trust.json ]", gate["run"])
            self.assertIn('echo "enabled=false"', gate["run"])

    def test_only_update_yml_accepts(self):
        dec = by_name(self.upd, "News - verify and decide")[0]
        self.assertEqual(dec["run"].strip(), "bash news_publisher_web/ci/news_step.sh accept")
        cf = by_name(self.mkt, "News - carry the anchored publication forward")[0]
        self.assertEqual(cf["run"].strip(), "bash news_publisher_web/ci/news_step.sh carry-forward")
        for name in sorted(os.listdir(WF)):
            text, _ = load(name)
            if name != "update.yml":
                with self.subTest(workflow=name):
                    self.assertNotIn("news_step.sh accept", text)
                    self.assertNotIn("--mode accept", text)

    def test_market_data_has_no_news_repository_access_and_saves_no_anchor(self):
        for needle in ("stocklens-news", "NEWS_REPO_DEPLOY_KEY", "actions/cache/save", "path: news-repo", "actions/checkout@v4\n        with"):
            self.assertNotIn(needle, self.mkt_text, needle)

    def test_the_news_repository_checkout_is_read_only_and_sparse(self):
        co = by_name(self.upd, "News - check out the published news file")[0]
        w = co["with"]
        self.assertEqual(co["uses"], "actions/checkout@v4")
        self.assertEqual(w["repository"], "Arnavdev11/stocklens-news")
        self.assertEqual(w["ref"], "main")
        self.assertEqual(w["path"], "news-repo")
        self.assertIs(w["persist-credentials"], False)
        self.assertEqual(w["sparse-checkout"].strip(), "news/approved_news.json")
        self.assertEqual(w["ssh-key"], "${{ secrets.NEWS_REPO_DEPLOY_KEY }}")
        self.assertIs(co["continue-on-error"], True)
        self.assertEqual(self.upd_text.count("NEWS_REPO_DEPLOY_KEY"), 1)

    def test_the_cache_anchor_is_saved_only_by_update_yml_and_only_for_a_new_anchor(self):
        sv = by_name(self.upd, "News - save the new cache anchor")
        self.assertEqual(len(sv), 1)
        self.assertEqual(sv[0]["uses"], "actions/cache/save@v4")
        self.assertIn("steps.newsdecide.outputs.new_anchor == 'true'", sv[0]["if"])
        self.assertTrue(sv[0]["with"]["key"].startswith("news-anchor-"))
        for name in sorted(os.listdir(WF)):
            text, _ = load(name)
            if name != "update.yml":
                self.assertNotIn("news-anchor-${{", text, name)

    def test_public_display_is_enabled_only_for_signed_daily_editions_and_no_test_override_is_set(self):
        for name in sorted(os.listdir(WF)):
            text, _ = load(name)
            with self.subTest(workflow=name):
                expected = 1 if name in ("update.yml", "market_data.yml") else 0
                self.assertEqual(text.count('NEWS_PUBLIC_DISPLAY_APPROVED: "true"'), expected)
                self.assertNotIn("NEWS_SITE_BASE", text)
        for doc in (self.upd, self.mkt):
            for s in steps(doc):
                run = str(s.get("run", ""))
                if "news_step.sh" in run:
                    self.assertEqual(s["env"]["NEWS_PUBLIC_DISPLAY_APPROVED"], "false")
                if "news_feed/ci/feed_step.sh" in run:
                    self.assertEqual(s["env"]["NEWS_PUBLIC_DISPLAY_APPROVED"], "true")

    def test_every_pages_deploying_workflow_runs_the_news_step(self):
        for name in sorted(os.listdir(WF)):
            text, _ = load(name)
            if "upload-pages-artifact" in text or "deploy-pages" in text:
                with self.subTest(workflow=name):
                    if name == "publish_site_only.yml":
                        # the website-only publish runs no news step: it refuses to run at all once news is set up, so it can never publish
                        # a site without the anchored news publication (or with an unverified one)
                        self.assertNotIn("news_step.sh", text)
                        self.assertIn('if [ -f news_trust.json ]; then echo "::error::news_trust.json exists', text)
                        continue
                    self.assertIn("news_publisher_web/ci/news_step.sh", text)
                    self.assertIn(name, ("update.yml", "market_data.yml"))

    def test_existing_steps_and_concurrency_are_unchanged(self):
        self.assertEqual(self.upd["concurrency"], {"group": "stocklens-ledger", "cancel-in-progress": False})
        self.assertEqual(self.mkt["concurrency"], {"group": "stocklens-market", "cancel-in-progress": False})
        self.assertEqual(self.upd["permissions"], {"contents": "read", "actions": "read"})
        self.assertEqual(self.mkt["permissions"], {"contents": "read"})

    def test_no_test_signing_key_is_trusted_in_production(self):
        path = os.path.join(ROOT, "news_trust.json")
        if not os.path.exists(path):
            self.skipTest("news_trust.json is not committed: news is not set up (dormant)")
        with open(path, encoding="utf-8") as f:
            t = PB.load_trust(f.read())
        self.assertNotIn(t["key_id"], TEST_KEY_IDS)


def node_ok():
    if not (NODE and BASH):
        return False
    try:
        v = subprocess.run([NODE, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
        return int(v.lstrip("v").split(".")[0]) >= 18
    except Exception:
        return False



class NewsEditionsWiring(unittest.TestCase):
    """The signed News Admin editions: public display is enabled only in the two verified site-deploy steps."""
    def setUp(self):
        self.upd_text, self.upd = load("update.yml")
        self.mkt_text, self.mkt = load("market_data.yml")

    def test_both_deploying_workflows_run_the_step_after_the_news_steps_and_before_the_upload(self):
        for doc in (self.upd, self.mkt):
            names = [s.get("name") for s in steps(doc)]
            run = by_name(doc, "News editions - fetch, verify and decide")
            self.assertEqual(len(run), 1)
            self.assertEqual(run[0]["run"].strip(), "bash news_feed/ci/feed_step.sh _site")
            self.assertEqual(run[0]["if"], "hashFiles('news_feed_trust.json') != ''")
            self.assertEqual(run[0]["env"]["NEWS_PUBLIC_DISPLAY_APPROVED"], "true")
            i, u = names.index("News editions - fetch, verify and decide"), names.index("Upload Pages artifact")
            self.assertTrue(max(j for j, n in enumerate(names) if str(n).startswith("News - ")) < i < u)
            rs = by_name(doc, "News editions - restore the cache anchor")[0]
            self.assertEqual((rs["uses"], rs["with"]["path"], rs["with"]["restore-keys"]), ("actions/cache/restore@v4", "news-feed-anchor", "news-feed-anchor-"))

    def test_only_update_yml_saves_the_editions_anchor(self):
        sv = by_name(self.upd, "News editions - save the new cache anchor")
        self.assertEqual(len(sv), 1)
        self.assertEqual((sv[0]["uses"], sv[0]["with"]["path"]), ("actions/cache/save@v4", "news-feed-anchor"))
        self.assertTrue(sv[0]["with"]["key"].startswith("news-feed-anchor-"))
        for name in sorted(os.listdir(WF)):
            if name != "update.yml":
                self.assertNotIn("news-feed-anchor-${{", load(name)[0], name)

    def test_configured_and_publicly_enabled_today(self):
        trust_path = os.path.join(ROOT, "news_feed_trust.json")
        self.assertTrue(os.path.isfile(trust_path), "the production website trust file must be committed")
        with open(trust_path, encoding="utf-8") as f:
            trust = json.load(f)
        self.assertEqual(trust.get("format"), "stocklens-news-feed-trust")
        self.assertEqual(trust.get("version"), 1)
        self.assertEqual(trust.get("audience"), "getstocklens.in")
        self.assertEqual(trust.get("feed_url"), "https://stocklens-news-feed.pages.dev")
        self.assertEqual((trust.get("min_sequence"), trust.get("min_feed_version")), (1, 0))
        self.assertTrue(isinstance(trust.get("keys"), list) and trust["keys"])
        for key in trust["keys"]:
            self.assertEqual(set(key), {"key_id", "public_key"})
            self.assertTrue(key["key_id"].startswith("k_"))
            self.assertTrue(key["public_key"])
        self.assertEqual(self.upd_text.count('NEWS_PUBLIC_DISPLAY_APPROVED: "true"') + self.mkt_text.count('NEWS_PUBLIC_DISPLAY_APPROVED: "true"'), 2)
        # Exactly one enabled gate per deploying workflow; legacy publisher steps remain closed.
        for doc in (self.upd, self.mkt):
            run = by_name(doc, "News editions - fetch, verify and decide")
            self.assertEqual(len(run), 1)
            self.assertEqual(run[0]["env"]["NEWS_PUBLIC_DISPLAY_APPROVED"], "true")

    def test_the_website_only_publish_refuses_once_the_editions_feed_is_set_up(self):
        text, _ = load("publish_site_only.yml")
        self.assertIn('if [ -f news_feed_trust.json ]; then echo "::error::news_feed_trust.json exists', text)
        self.assertNotIn("feed_step.sh", text)


class _Quiet(http.server.SimpleHTTPRequestHandler):
    status_override = {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        path = self.path.split("?")[0]
        code = self.status_override.get(path)
        if code:
            self.send_response(code)
            self.end_headers()
            return
        self.path = path
        return super().do_GET()


@unittest.skipUnless(node_ok(), "Node.js 18+ and bash are needed")
class NewsStepScript(unittest.TestCase):
    """news_step.sh end to end, with 127.0.0.1 standing in for the published site"""

    @classmethod
    def setUpClass(cls):
        cls.fx = tempfile.mkdtemp(prefix="newsfx-")
        subprocess.run([NODE, os.path.join(ROOT, "tests", "news_publication_fixtures.js"), cls.fx], check=True, capture_output=True, timeout=120)
        cls.site = tempfile.mkdtemp(prefix="newssite-")
        os.makedirs(os.path.join(cls.site, "out"))
        handler = functools.partial(_Quiet, directory=cls.site)
        cls.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d/out" % cls.httpd.server_address[1]
        cls.shim = tempfile.mkdtemp(prefix="pyshim-")
        os.symlink(sys.executable, os.path.join(cls.shim, "python"))

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        for d in (cls.fx, cls.site, cls.shim):
            shutil.rmtree(d, ignore_errors=True)

    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="newswork-")
        os.makedirs(os.path.join(self.work, "_site", "out"))
        for f in os.listdir(os.path.join(self.site, "out")):
            os.remove(os.path.join(self.site, "out", f))
        _Quiet.status_override = {}

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def fx_bytes(self, name):
        with open(os.path.join(self.fx, name + ".json"), "rb") as f:
            return f.read()

    def put(self, rel, data):
        p = os.path.join(self.work, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode())

    def live(self, name, data):
        with open(os.path.join(self.site, "out", name), "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode())

    def trust(self, bootstrap=None, hours=24):
        t = json.loads(self.fx_bytes("trust"))
        if bootstrap:
            exp = (dt.datetime.now(PB.IST) + dt.timedelta(hours=hours)).replace(microsecond=0).isoformat()
            t.update(version=2, bootstrap_payload_sha256=json.loads(self.fx_bytes(bootstrap))["payload_sha256"], bootstrap_expires_at=exp)
        self.put("news_trust.json", json.dumps(t))

    def state(self, name):
        doc, problems = PB.check_publication(self.fx_bytes(name), PB.load_trust(self.fx_bytes("trust").decode()))
        self.assertEqual(problems, [])
        return PB.state_text(doc, dt.datetime.now(PB.IST))

    def run_step(self, mode):
        out = os.path.join(self.work, "gh_output")
        env = dict(os.environ, REPO="Arnavdev11/stock", NEWS_SITE_BASE=self.base, GITHUB_OUTPUT=out, GITHUB_RUN_ID="1",
                   NEWS_PUBLIC_DISPLAY_APPROVED="true", PYTHONPATH=ROOT, PATH=self.shim + os.pathsep + os.environ.get("PATH", ""))
        r = subprocess.run([BASH, SCRIPT, mode], cwd=self.work, env=env, capture_output=True, text=True, timeout=120)
        outputs = {}
        if os.path.exists(out):
            with open(out) as f:
                outputs = dict(line.strip().split("=", 1) for line in f if "=" in line)
        return r, outputs

    def site_file(self, name):
        p = os.path.join(self.work, "_site", "out", name)
        if not os.path.exists(p):
            return None
        with open(p, "rb") as f:
            return f.read()

    # NOTE: fixture publications p100/p200 were exported on 2026-12-12; tests that need a FRESH new publication use the bootstrap
    # path (no freshness check) or an existing anchor with the equal-sequence rule, so they do not depend on today's date.

    def test_first_publication_without_bootstrap_fails_closed(self):
        self.trust()
        self.put("news-repo/news/approved_news.json", self.fx_bytes("p200"))
        r, o = self.run_step("accept")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(o.get("new_anchor"), "false")
        self.assertIsNone(self.site_file("news.json"))
        self.assertIsNone(self.site_file("news_state.json"))

    def test_owner_named_bootstrap_is_accepted_and_the_cache_anchor_is_prepared(self):
        self.trust(bootstrap="p200")
        self.put("news-repo/news/approved_news.json", self.fx_bytes("p200"))
        r, o = self.run_step("accept")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((o.get("new_anchor"), o.get("sequence")), ("true", "200"))
        self.assertEqual(self.site_file("news.json"), self.fx_bytes("p200"))
        with open(os.path.join(self.work, "news-anchor", "news_state.json"), "rb") as f:
            self.assertEqual(f.read(), self.site_file("news_state.json"))

    def test_expired_bootstrap_fails_closed(self):
        self.trust(bootstrap="p200", hours=-1)
        self.put("news-repo/news/approved_news.json", self.fx_bytes("p200"))
        r, o = self.run_step("accept")
        self.assertEqual((r.returncode, o.get("new_anchor")), (0, "false"))
        self.assertIsNone(self.site_file("news_state.json"))

    def test_replay_against_the_live_anchor_keeps_the_live_publication(self):
        self.trust()
        self.live("news_state.json", self.state("p200"))
        self.live("news.json", self.fx_bytes("p200"))
        self.put("news-repo/news/approved_news.json", self.fx_bytes("p100"))
        r, o = self.run_step("accept")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("replay", r.stdout)
        self.assertEqual(o.get("new_anchor"), "false")
        self.assertEqual(self.site_file("news.json"), self.fx_bytes("p200"))
        self.assertEqual(json.loads(self.site_file("news_state.json"))["sequence"], 200)

    def test_carry_forward_ignores_a_candidate_on_disk_and_redeploys_only_the_anchored_publication(self):
        self.trust(bootstrap="p500_empty")
        self.live("news_state.json", self.state("p200"))
        self.live("news.json", self.fx_bytes("p200"))
        self.put("news-repo/news/approved_news.json", self.fx_bytes("p500_empty"))   # even if present, never read in this mode
        r, o = self.run_step("carry-forward")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('"action": "keep"', r.stdout)
        self.assertEqual(o.get("new_anchor"), "false")
        self.assertEqual(self.site_file("news.json"), self.fx_bytes("p200"))
        self.assertFalse(os.path.exists(os.path.join(self.work, "news-anchor")))

    def test_carry_forward_with_a_mismatched_live_publication_deploys_no_news_but_carries_the_anchor(self):
        self.trust()
        self.live("news_state.json", self.state("p200"))
        self.live("news.json", self.fx_bytes("p200_other"))
        r, o = self.run_step("carry-forward")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIsNone(self.site_file("news.json"))
        self.assertEqual(json.loads(self.site_file("news_state.json"))["sequence"], 200)

    def test_an_unreadable_live_anchor_with_no_cache_stops_the_deploy(self):
        self.trust()
        _Quiet.status_override = {"/out/news_state.json": 500}
        for mode in ("accept", "carry-forward"):
            r, _ = self.run_step(mode)
            self.assertEqual(r.returncode, 2, mode + r.stdout + r.stderr)

    def test_the_cache_anchor_is_used_when_the_live_one_is_unreadable(self):
        self.trust()
        _Quiet.status_override = {"/out/news_state.json": 500}
        self.put("news-anchor/news_state.json", self.state("p200"))
        self.put("news-repo/news/approved_news.json", self.fx_bytes("p100"))
        r, o = self.run_step("accept")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("replay", r.stdout)


if __name__ == "__main__":
    unittest.main()
