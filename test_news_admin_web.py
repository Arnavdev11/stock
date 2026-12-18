"""
Offline tests: the single-file News Admin page (news_admin_web/).

  * runs the Node.js test suites tests/test_news_admin_web.js (import, hostile files, vault, built-page security checks) and
    tests/test_news_admin_web_security.js (phase 2 hardening: KDF policy, field lengths, decompression limits, tampering, XSS,
    parser time limits);
  * checks that version 1.0.0 of the page is kept byte-for-byte as a backup;
  * checks that the built StockLensNewsAdmin.html matches its sources;
  * parity: the page's JavaScript rules give the same answers as the Python rules of phase 1 (copy check, categories, rights,
    link normalisation, dates, symbol verification, summary checks);
  * isolation: the page folder holds no Python, server or installer, and the site build never copies it.

Skipped when Node.js 18+ is not installed.
"""
import json
import os
import re
import shutil
import subprocess
import unittest

from news_admin import categories as C
from news_admin import duplicates as D
from news_admin import parsing as P
from news_admin import rights as R
from news_admin import symbols as S
from news_admin import text as T

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ROOT, "news_admin_web")
NODE = shutil.which("node")


def node_ok():
    if not NODE:
        return False
    try:
        v = subprocess.run([NODE, "--version"], capture_output=True, text=True, timeout=20).stdout.strip()
        major, minor = (int(x) for x in v.lstrip("v").split(".")[:2])
        return (major, minor) >= (18, 15)                     # --test-reporter exists from 18.15
    except Exception:
        return False


HAVE_NODE = node_ok()
needs_node = unittest.skipUnless(HAVE_NODE, "Node.js 18.15+ is not installed")

# The Node suites use node:test. Its default reporter on a non-terminal stdout changed from "tap" to "spec" in Node 23 (the
# summary lines changed from a "#" prefix to an "ℹ" prefix), so the reporter is always named explicitly, and the TAP summary is
# parsed and checked in full rather than string-matched.
NODE_TEST = [NODE, "--test-reporter=tap"] if NODE else []
SUMMARY_RE = re.compile(r"^# (tests|suites|pass|fail|cancelled|skipped|todo) (\d+)\s*$", re.M)


def node_summary(stdout):
    return {k: int(v) for k, v in SUMMARY_RE.findall(stdout)}


def assert_node_suite_passed(tc, r):
    """exit code 0 AND a TAP summary in which every test ran and passed (none failed, cancelled, skipped or todo)"""
    tail = r.stdout[-3000:] + r.stderr[-2000:]
    tc.assertEqual(r.returncode, 0, tail)
    s = node_summary(r.stdout)
    for k in ("tests", "pass", "fail", "cancelled", "skipped", "todo"):
        tc.assertIn(k, s, "no TAP summary line for %r in the output:\n%s" % (k, tail))
    tc.assertGreater(s["tests"], 0, tail)
    tc.assertEqual((s["pass"], s["fail"], s["cancelled"], s["skipped"], s["todo"]), (s["tests"], 0, 0, 0, 0), tail)

JS_RUNNER = r"""
const NA = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
const dir = NA.directory.fromDoc(cases.directory);
const out = {
  copy: cases.copy.map(([a, b]) => NA.text.copiedRuns(a, b)),
  suggest: cases.suggest.map(([s, t]) => NA.categories.suggest(s, t)),
  rights: cases.rights.map(([st, u, n]) => { const r = NA.rights.assess(st, u, n); return [r.status, r.family]; }),
  urls: cases.urls.map((u) => NA.duplicates.normaliseUrl(u)),
  dates: cases.dates.map(([d, t]) => { const r = NA.dates.parseWhen(d, t); return [r.published_at, r.time_known, !!r.problem]; }),
  resolve: cases.resolve.map(([s, i, n, m]) => { const r = NA.directory.resolve(dir, s, i, n, m); return [r.status, r.company && r.company.symbol, r.candidates.map((c) => c.symbol)]; }),
  summary: cases.summary.map((s) => NA.text.summaryProblems(s).map((p) => p.split(":")[0])),
  headline: cases.headline.map((s) => NA.text.normaliseHeadline(s)),
};
process.stdout.write(JSON.stringify(out));
"""


FINAL = os.path.join(WEB, "StockLensNewsAdmin-Final.html")


def run_node(suite, html=None):
    env = dict(os.environ)
    env.pop("NA_HTML", None)
    if html:
        env["NA_HTML"] = html                       # run the suite against the code inside a built page, not the source
    return subprocess.run(NODE_TEST + [os.path.join(ROOT, "tests", suite)], capture_output=True, text=True, timeout=900, cwd=ROOT, env=env)


class NodeSuiteTests(unittest.TestCase):
    @needs_node
    def test_node_suite_passes(self):
        r = run_node("test_news_admin_web.js")
        assert_node_suite_passed(self, r)

    @needs_node
    def test_node_security_suite_passes(self):
        r = run_node("test_news_admin_web_security.js")
        assert_node_suite_passed(self, r)

    @needs_node
    def test_both_node_suites_pass_against_the_delivered_final_page(self):
        for suite in ("test_news_admin_web.js", "test_news_admin_web_security.js"):
            with self.subTest(suite=suite):
                r = run_node(suite, FINAL)
                assert_node_suite_passed(self, r)

    def test_the_final_page_is_still_the_audited_1_0_1(self):
        # StockLensNewsAdmin-Final.html stays the delivered, audited 1.0.1 page; development (1.1.0, signed export) is
        # StockLensNewsAdmin.html and is not yet a delivered release.
        with open(FINAL, "rb") as a, open(os.path.join(WEB, "backup", "StockLensNewsAdmin-1.0.1.html"), "rb") as b:
            self.assertEqual(a.read(), b.read())

    @needs_node
    def test_both_node_suites_pass_against_the_development_page(self):
        for suite in ("test_news_admin_web.js", "test_news_admin_web_security.js"):
            with self.subTest(suite=suite):
                r = run_node(suite, os.path.join(WEB, "StockLensNewsAdmin.html"))
                assert_node_suite_passed(self, r)

    @needs_node
    def test_publisher_suite_passes_on_the_sources_and_on_both_built_pages(self):
        pub = os.path.join(ROOT, "news_publisher_web", "StockLensNewsPublisher.html")
        for label, env in (("sources", {}), ("built admin page", {"NA_HTML": os.path.join(WEB, "StockLensNewsAdmin.html")}), ("built publisher page", {"NP_HTML": pub})):
            with self.subTest(run=label):
                e = dict(os.environ)
                e.pop("NA_HTML", None); e.pop("NP_HTML", None); e.update(env)
                r = subprocess.run(NODE_TEST + [os.path.join(ROOT, "tests", "test_news_publisher_web.js")], capture_output=True, text=True, timeout=900, cwd=ROOT, env=e)
                assert_node_suite_passed(self, r)

    @needs_node
    def test_publisher_page_is_up_to_date(self):
        r = subprocess.run([NODE, os.path.join(ROOT, "news_publisher_web", "build.js"), "--check"], capture_output=True, text=True, timeout=120, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_version_1_0_1_is_kept_untouched(self):
        import hashlib
        with open(os.path.join(WEB, "backup", "StockLensNewsAdmin-1.0.1.html"), "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), "34e6b9d4f25ee7a7b4e851bbce2412657011fe08d3eb133c0ae557f67f07238b")

    def test_the_previous_page_is_kept_untouched_as_a_backup(self):
        import hashlib
        with open(os.path.join(WEB, "backup", "StockLensNewsAdmin-1.0.0.html"), "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), "0dc5f6ec56beea3a2d847025072501933830d7bd116b628e71b8bf8c4d9b9930")

    @needs_node
    def test_built_page_is_up_to_date(self):
        r = subprocess.run([NODE, os.path.join(WEB, "build.js"), "--check"], capture_output=True, text=True, timeout=120, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)


@needs_node
class ParityTests(unittest.TestCase):
    """The JavaScript port must agree with the Python rules on the same inputs."""

    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "tests", "fixtures", "news_admin", "stock_directory_sample.json"), encoding="utf-8") as f:
            cls.directory_doc = json.load(f)
        cls.directory = S.Directory.from_doc(cls.directory_doc)
        src = ("The Company has received a Letter of Award from a state power utility for setting up a 500 MW solar project on an "
               "engineering, procurement and construction basis.")
        cls.cases = {
            "directory": cls.directory_doc,
            "copy": [["It has received a Letter of Award from a state power utility.", src],
                     ["It has received a Letter of Award from one state utility.", src],
                     ["RECEIVED A LETTER OF AWARD -- FROM A STATE, POWER UTILITY!", src],
                     ["received a letter of award from a state power utility and also the project on an engineering procurement and construction basis it said", src],
                     ["short", src], ["Rupee’s fall: the rupee’s worst week since May", "the rupee's worst week since May began, traders said"]],
            "suggest": [[s, t] for s in ("corporate_announcements", "business_market_headlines") for t in (
                "Financial results for the quarter ended September 30", "Award of Order / Receipt of Order", "Acquisition of 51% stake",
                "Board approves QIP of up to Rs 2,000 crore", "Record date for interim dividend", "Disclosure under Regulation 31 - creation of pledge",
                "CRISIL reaffirms credit rating", "Change in Directors/KMP - appointment of CFO", "Commissioning of new plant at Hosur",
                "Receipt of show cause notice from SEBI", "Promoter group buys shares in a block deal", "Cabinet approves trade policy changes",
                "CPI inflation eases in November", "General updates", "Receipt Of Order from the Ministry of Defence", "L&T receives a significant order")],
            "rights": [["exchange_filing", "https://nsearchives.nseindia.com/corporate/x.pdf", "NSE"],
                       ["exchange_filing", "https://www.bseindia.com/xml-data/x.pdf", "BSE"],
                       ["media", "https://www.livemint.com/markets/x", "Mint"],
                       ["government_regulator", "https://www.sebi.gov.in/x.html", "SEBI"],
                       ["government_regulator", "https://pib.gov.in/PressReleasePage.aspx?PRID=1", "PIB"],
                       ["government_regulator", "https://www.rbi.org.in/x", "RBI"],
                       ["company_release", "https://www.infosys.com/newsroom/x.html", "Infosys"],
                       ["company_release", "https://www.moneycontrol.com/news/x", "Infosys"],
                       ["media", "https://bit.ly/x", "Mint"], ["media", "http://www.livemint.com/x", "Mint"], ["media", "", "Mint"],
                       ["media", "https://www.livemint.com/x", ""], ["media", "https://www.google.com/url?q=https://x", "Mint"]],
            "urls": ["https://www.livemint.com/x/?utm_source=tw&b=2&a=1#top", "HTTPS://WWW.Example.com:443/a/", "https://www.bseindia.com/a?scripcd=500114",
                     "https://example.com", "https://x.example/p?fbclid=1&q=2"],
            "dates": [["11-Dec-2026 18:20:15", None], ["11-12-2026", "17:05"], ["03/04/2026", None], ["2026-12-09", None], ["11 Dec 2026", "8:30 PM"],
                      ["December 11, 2026", None], ["11.12.2026", "09.15"], ["11-12-2026", "18:45 IST"], ["2026-12-11T12:00:00Z", None],
                      ["31-02-2026", None], ["11-12-2026", "25:99"], ["yesterday", None], ["", None]],
            "resolve": [["lt", "", "", False], ["M&M", "", "", False], ["", "INE467B01029", "", False], ["INFY", "INE467B01029", "", False],
                        ["TCSS", "", "", False], ["", "", "Tata Consultancy Services Limited", False], ["", "", "Hindustan Aeronautics Ltd", False],
                        ["Market-wide", "", "", True], ["market-wide", "", "", False], ["", "", "", True], ["TATA", "INE081A01020", "", False],
                        ["", "", "21st Century Management Services Limited", False]],
            "summary": ["The company said it won an order from a state utility.", "", "too short", "x" * 281, "one line here ok\ntwo line here ok\nthree",
                        "first line of text\n\nsecond line", "The company <b>won</b> an order from a utility.", "The company won an order; see https://x.example ok."],
            "headline": ["L&T wins order!", "l&t WINS order", "Rupee’s fall"],
        }
        r = subprocess.run([NODE, "-e", JS_RUNNER, os.path.join(WEB, "src", "core.js")], input=json.dumps(cls.cases), capture_output=True,
                           text=True, timeout=120, cwd=ROOT)
        if r.returncode != 0:
            raise RuntimeError(r.stderr)
        cls.js = json.loads(r.stdout)

    def test_copy_check(self):
        self.assertEqual(self.js["copy"], [T.copied_runs(a, b) for a, b in self.cases["copy"]])

    def test_category_suggestions(self):
        self.assertEqual(self.js["suggest"], [C.suggest(s, t) for s, t in self.cases["suggest"]])

    def test_rights(self):
        want = []
        for st, u, n in self.cases["rights"]:
            a = R.assess(st, u, n)
            want.append([a["status"], a["family"]])
        self.assertEqual(self.js["rights"], want)

    def test_link_normalisation(self):
        self.assertEqual(self.js["urls"], [D.normalise_url(u) for u in self.cases["urls"]])

    def test_dates(self):
        want = []
        for d, t in self.cases["dates"]:
            pa, known, prob = P.parse_when(d, t)
            want.append([pa, known, bool(prob)])
        self.assertEqual(self.js["dates"], want)

    def test_symbol_verification(self):
        want = []
        for s, i, n, m in self.cases["resolve"]:
            r = self.directory.resolve(s, i, n, market_wide_allowed=m)
            want.append([r["status"], r["company"]["symbol"] if r["company"] else None, [c["symbol"] for c in r["candidates"]]])
        self.assertEqual(self.js["resolve"], want)

    def test_summary_rules(self):
        self.assertEqual(self.js["summary"], [[p.split(":")[0] for p in T.summary_problems(s)] for s in self.cases["summary"]])

    def test_headline_normalisation(self):
        self.assertEqual(self.js["headline"], [T.normalise_headline(s) for s in self.cases["headline"]])


class IsolationTests(unittest.TestCase):
    def test_the_page_folder_holds_no_server_installer_or_python(self):
        shipped = []
        for base, _, files in os.walk(WEB):
            if os.path.relpath(base, WEB).startswith("dev"):
                continue                                    # developer browser check, never shipped
            shipped += [os.path.relpath(os.path.join(base, f), WEB) for f in files if "__pycache__" not in base]
        for f in shipped:
            with self.subTest(file=f):
                self.assertFalse(re.search(r"\.(py|ps1|cmd|bat|exe|dll|msi|sh)$", f))
        self.assertIn("StockLensNewsAdmin.html", shipped)

    def test_the_site_build_never_copies_the_page(self):
        with open(os.path.join(ROOT, ".github", "workflows", "update.yml"), encoding="utf-8") as f:
            wf = f.read()
        self.assertNotIn("news_admin_web", wf)
        self.assertNotIn("StockLensNewsAdmin", wf)
        with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as f:
            self.assertNotIn("news_admin", f.read())

    def test_no_workflow_publishes_the_pages_and_the_site_reads_only_the_built_news_file(self):
        # The website build's news step is checked in test_news_workflows.py. No workflow copies the News Admin or the Publisher page.
        # index.html has one news reader: the Corporate News & Announcements dashboard module. It may read only the same-origin out/news.json
        # (written by the build only when the publication verifies AND the display gate is "true"); it never reads the anchor
        # (news_state.json), the news repository or any GitHub address, and nothing else in the page mentions the news file.
        wfdir = os.path.join(ROOT, ".github", "workflows")
        for name in sorted(os.listdir(wfdir)):
            with open(os.path.join(wfdir, name), encoding="utf-8") as f:
                wf = f.read()
            for needle in ("StockLensNewsPublisher", "StockLensNewsAdmin", "news_admin_web/", ".slnvault"):
                with self.subTest(workflow=name, needle=needle):
                    self.assertNotIn(needle, wf)
        with open(os.path.join(ROOT, "index.html"), encoding="utf-8") as f:
            page = f.read()
        tag = '<script type="module" id="stocklens-announcements">'
        self.assertEqual(page.count(tag), 1)
        module = page.split(tag)[1].split("</script>")[0]
        rest = page.replace(tag + module + "</script>", "")
        for needle in ("news_state.json", "out/news.json", "stocklens-news", "api.github.com", "news.json"):
            with self.subTest(outside_module=needle):
                self.assertNotIn(needle, rest)
        for needle in ("news_state.json", "api.github.com", "github.com", "raw.githubusercontent", "approved_news.json", "news_trust",
                       "NEWS_PUBLIC_DISPLAY_APPROVED", "localStorage", "sessionStorage", "XMLHttpRequest"):
            with self.subTest(in_module=needle):
                self.assertNotIn(needle, module)
        self.assertEqual(module.replace("stocklens-news-publication", "").replace("stocklens-news-editions-display", "").count("stocklens-news"), 0)   # only the two format names
        self.assertEqual(module.count('var FILE="out/news.json"'), 1)
        self.assertEqual(module.count('var EFILE="out/news_editions.json"'), 1)       # the signed daily editions, also built and gated by the website build
        self.assertEqual(module.count("fetch("), 1)
        self.assertIn("fetch(f,", module)
        self.assertIn("Promise.all([get(FILE),get(EFILE)])", module)
        self.assertFalse(os.path.exists(os.path.join(ROOT, "news_trust.json")))

if __name__ == "__main__":
    unittest.main()
