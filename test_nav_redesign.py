"""
Guards for the header and navigation redesign (tests/approved_nav_redesign_edits.json, guard_update_yml.without_nav_redesign).
  * the recorded edits are exactly the ones that were approved (SHA-256 of the edit list);
  * reversing them gives back index.html of the base commit byte for byte (so nothing ELSE in the page changed);
  * a page with only part of the redesign, or with any other change, is not hidden by the reversal;
  * books/index.html differs from the base commit only in its top-bar items;
  * the news display safety state is unchanged: no news_trust.json, the display gate is "false" in both workflows,
    and the page's only news reader is the announcements module, which reads only out/news.json.
Run: python -m unittest test_nav_redesign
"""
import hashlib
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import guard_update_yml as G

ROOT = Path(__file__).parent
DOC = json.loads((ROOT / "tests" / "approved_nav_redesign_edits.json").read_text(encoding="utf-8"))
PAGE = (ROOT / "index.html").read_text(encoding="utf-8")


def at_base(path):
    if shutil.which("git") is None:
        return None
    r = subprocess.run(["git", "show", DOC["base_commit"] + ":" + path], cwd=str(ROOT), capture_output=True)
    return r.stdout.decode("utf-8") if r.returncode == 0 else None


class EditRecord(unittest.TestCase):
    def test_the_edit_list_is_the_approved_one(self):
        blob = json.dumps(DOC["edits"], ensure_ascii=False, sort_keys=True)
        self.assertEqual(hashlib.sha256(blob.encode("utf-8")).hexdigest(), DOC["sha256_of_edits"])
        self.assertTrue(DOC["edits"])
        page = G.without_news_classification(G.without_news_editions(PAGE))                              # the newer approved integration edits are reversed first
        for e in DOC["edits"]:
            self.assertEqual(page.count(e["new"]), 1)

    def test_reversal_gives_back_the_base_page_exactly(self):
        base = at_base("index.html")
        if base is None:
            self.skipTest("git history for %s is not available here" % DOC["base_commit"])
        self.assertEqual(G.without_nav_redesign(PAGE), base)
        self.assertEqual(G.without_nav_redesign(base), base)            # a page without the redesign comes back unchanged

    def test_other_changes_are_still_detected(self):
        changed = PAGE.replace("<title>", "<title>x", 1)
        self.assertNotEqual(G.without_nav_redesign(changed), G.without_nav_redesign(PAGE))
        partial = PAGE.replace(DOC["edits"][0]["new"], DOC["edits"][0]["old"], 1)
        with self.assertRaises(ValueError):
            G.without_nav_redesign(partial)
        twice = PAGE + DOC["edits"][-1]["new"]
        with self.assertRaises(ValueError):
            G.without_nav_redesign(twice)


class Navigation(unittest.TestCase):
    def test_bar_order_and_items(self):
        nav = PAGE.split('<script type="module" id="stocklens-nav">')[1].split("</script>")[0]
        self.assertIn('{key:"shareholding",label:"Shareholding",bar:false', nav)       # kept as a Stock Detail section, not a bar item
        self.assertNotIn('data-gb-compare="1">Compare</a></li>', nav)                 # Compare is no longer a bar item
        self.assertIn('var NEWS_HASH="#news",NEWS_LABEL="Corporate News & Announcements";', nav)
        keys = re.findall(r'\{key:"([a-z]+)",label:"([^"]+)"(,bar:false)?', nav)
        self.assertEqual([k for k, _, off in keys if not off], ["overview", "fundamentals", "financials", "technical", "research"])

    def test_compare_entry_points_and_limits(self):
        cmp = PAGE.split('<script type="module" id="stocklens-compare">')[1].split("</script>")[0]
        self.assertIn("var MIN=5,MAX=5,RESULTS=10;", cmp)                                  # exactly five stocks
        self.assertIn('<a href="#compare-pick" data-home-compare="1">', cmp)               # the homepage link
        self.assertIn('href="#compare-pick=', cmp)                                         # "Compare with..." on Stock Detail
        self.assertNotIn('type="checkbox"', cmp.split("/* ---------- the picker")[1])      # the picker never lists every stock

    def test_books_page_bar(self):
        books = (ROOT / "books" / "index.html").read_text(encoding="utf-8")
        labels = [re.sub(r"<[^>]+>", "", x).replace("&amp;", "&").strip() for x in re.findall(r'<li><a href="[^"]*"[^>]*>(.*?)</a></li>', books.split("</nav>")[0])]
        self.assertEqual(labels[-7:], ["Overview", "Fundamentals", "Financials", "Technical", "Research", "Corporate News & Announcements", "Books"])
        base = at_base("books/index.html")
        if base is None:
            return
        removed = [l for l in base.splitlines() if l not in books.splitlines()]
        added = [l for l in books.splitlines() if l not in base.splitlines()]
        self.assertEqual(removed, ['<li><a href="../" title="Choose a stock on the home page to see its shareholding">Shareholding</a></li>', '<li><a href="../#compare-pick">Compare</a></li>'])
        self.assertEqual(len(added), 1, added)
        self.assertIn('<li><a href="../#news">Corporate News &amp; Announcements</a></li>', added[0])


class NewsSafety(unittest.TestCase):
    def test_gate_and_trust_file_unchanged(self):
        self.assertFalse((ROOT / "news_trust.json").exists())
        self.assertFalse((ROOT / "out" / "news.json").exists())
        for wf in ("update.yml", "market_data.yml"):
            text = (ROOT / ".github" / "workflows" / wf).read_text(encoding="utf-8")
            self.assertIn('NEWS_PUBLIC_DISPLAY_APPROVED: "false"', text)  # the legacy publisher remains closed
            self.assertEqual(text.count('NEWS_PUBLIC_DISPLAY_APPROVED: "true"'), 1)
            step_name = "- name: News editions - fetch, verify and decide"
            start = text.index(step_name)
            end = text.find("\n      - name:", start + len(step_name))
            feed_step = text[start:] if end < 0 else text[start:end]
            self.assertIn('NEWS_PUBLIC_DISPLAY_APPROVED: "true"', feed_step)

    def test_the_dashboard_reads_only_the_built_file(self):
        tag = '<script type="module" id="stocklens-announcements">'
        self.assertEqual(PAGE.count(tag), 1)
        module = PAGE.split(tag)[1].split("</script>")[0]
        self.assertEqual(re.findall(r"fetch\(([^,)]+)", module), ["f"])                     # one fetch, in get(f) ...
        self.assertEqual(re.findall(r"\bget\(([A-Z]+)\)", module), ["FILE", "EFILE"])      # ... called for exactly the two built files
        self.assertEqual(re.findall(r'var FILE="([^"]+)"', module), ["out/news.json"])
        self.assertEqual(re.findall(r'var EFILE="([^"]+)"', module), ["out/news_editions.json"])
        self.assertNotRegex(module, r"https?://")


if __name__ == "__main__":
    unittest.main()
