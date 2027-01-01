"""
Tests for news_feed (the website side of the Phase 1 news feed): independent signature verification with a separately pinned key,
replay/sequence protection, safe conversion, fail-closed behaviour and the display gate.

Fixtures (tests/fixtures/news_feed/) were generated with the REAL Phase 1 code (news_feed/dev/make_fixtures.mjs): its signEdition(),
buildFeed(), checkFeed() and textProblems(). oracle.json holds Phase 1's own verdicts, which this verifier must match.
THROWAWAY TEST KEYS ONLY - they are never trusted in production (see test_no_test_key_is_pinned_in_production).
"""
import datetime as dt
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from news_feed import edition_feed as F

ROOT = Path(__file__).resolve().parent
FIX = ROOT / "tests" / "fixtures" / "news_feed"
NOW = dt.datetime.fromisoformat("2026-12-18T12:00:00+05:30")
TRUST_A = (FIX / "trust-test-key-A.json").read_text(encoding="utf-8")
TRUST_B = (FIX / "trust-test-key-B.json").read_text(encoding="utf-8")
ORACLE = json.loads((FIX / "oracle.json").read_text(encoding="utf-8"))


# The fixtures are signed with throwaway TEST keys, which the production trust check refuses; these tests opt in explicitly.
def decide_t(*a, **k):
    return F.decide(*a, allow_test_keys=True, **k)


def load_trust_t(text):
    return F.load_trust(text, allow_test_keys=True)


def feed(name):
    return str(FIX / name)


def snapshot(name, now=NOW):
    """the display document a successful build would have deployed for this feed"""
    r = decide_t(TRUST_A, feed(name), [], True, now)
    assert r["decision"] == "publish", r
    return F.canonical(r["display"])


def live(text):
    return [("live site", "ok", text)]


class TempDir:
    def __enter__(self):
        self.d = tempfile.mkdtemp(prefix="news-feed-test-")
        return Path(self.d)

    def __exit__(self, *a):
        shutil.rmtree(self.d, ignore_errors=True)


def copy_feed(name, dst):
    shutil.copytree(feed(name), dst / "feed")
    return dst / "feed"


class IndependentVerification(unittest.TestCase):
    def test_agrees_with_the_phase1_verifier_on_every_fixture_feed(self):
        t = load_trust_t(TRUST_A)
        for name, verdict in ORACLE["feeds"].items():
            try:
                F.check_feed(feed(name), t, NOW)
                ok = True
            except F.Refused:
                ok = False
            self.assertEqual(ok, verdict["phase1_checkFeed_ok"], name)

    def test_text_rules_agree_with_phase1_textProblems(self):
        for t in ORACLE["texts"]:
            self.assertEqual(bool(F.text_problems(t["text"])), bool(t["phase1_problems"]), repr(t["text"][:30]))
        self.assertTrue(F.text_problems("lone \ud800 surrogate"))

    def test_a_key_pinned_only_in_another_trust_file_verifies_nothing(self):
        t = load_trust_t(TRUST_B)
        with self.assertRaisesRegex(F.Refused, "not pinned on the website"):
            F.check_feed(feed("feed1"), t, NOW)

    def test_display_holds_only_signed_values_and_the_exact_signed_text(self):
        d = F.check_feed(feed("feed2"), load_trust_t(TRUST_A), NOW)
        self.assertEqual([e["edition_date"] for e in d["editions"]], ["2026-12-18", "2026-12-17", "2026-12-16"])
        for e in d["editions"]:
            env = json.loads(e["signed_edition"])
            self.assertEqual(e["sequence"], env["payload"]["sequence"])
            self.assertEqual([i["text"] for i in e["items"]], [i["text"] for i in env["payload"]["items"]])   # byte for byte
            self.assertEqual(set(e), F.DISPLAY_EDITION_KEYS)
        secs = {i["section"] for e in d["editions"] for i in e["items"]}
        self.assertTrue(secs <= set(F.SECTION_OF.values()))
        d1 = F.check_feed(feed("feed1"), load_trust_t(TRUST_A), NOW)
        self.assertIn("mergers", {i["section"] for e in d1["editions"] for i in e["items"]})   # mergers-jvs -> the website's "mergers" section
        self.assertTrue(any("\u20b9" in i["text"] for e in d["editions"] for i in e["items"]))
        self.assertTrue(any("<b>not bold</b>" in i["text"] for e in d["editions"] for i in e["items"]))  # kept as text; the page escapes it


class AdminCategoryRouting(unittest.TestCase):
    def test_all_14_admin_categories_map_to_existing_website_sections(self):
        expected = {
            "financial-results": "other",
            "orders-and-contracts": "order-wins",
            "acquisitions-and-mergers": "other",
            "fundraising": "fundraising",
            "dividends-and-corporate-actions": "other",
            "insider-and-promoter-transactions": "insider-trading",
            "credit-ratings": "credit-ratings",
            "management-changes": "management-changes",
            "capex-and-expansion": "expansion-capex",
            "legal-and-regulatory": "other",
            "bulk-and-block-deals": "other",
            "government-and-policy": "other",
            "economy-and-markets": "other",
            "other-material-announcements": "other",
        }
        self.assertEqual({key: F.section_for(key, "General corporate announcement") for key in expected}, expected)

    def test_acquisition_and_merger_are_split_only_when_unambiguous(self):
        self.assertEqual(F.section_for("acquisitions-and-mergers", "Company acquired a controlling stake"), "acquisitions")
        self.assertEqual(F.section_for("acquisitions-and-mergers", "Company announces merger"), "mergers")
        self.assertEqual(F.section_for("acquisitions-and-mergers", "Acquisition and merger proposal"), "other")
        self.assertEqual(F.section_for("acquisitions-and-mergers", "Material corporate update"), "other")

    def test_bulk_and_block_remain_separate_and_mixed_items_go_to_other(self):
        self.assertEqual(F.section_for("bulk-and-block-deals", "Bulk deal disclosed"), "bulk-deals")
        self.assertEqual(F.section_for("bulk-and-block-deals", "Block deal disclosed"), "block-deals")
        self.assertEqual(F.section_for("bulk-and-block-deals", "Bulk and block deal disclosed"), "other")
        self.assertEqual(F.section_for("bulk-and-block-deals", "Shares traded between investors"), "other")

    def test_legacy_signed_category_keys_remain_supported(self):
        self.assertEqual(F.section_for("order-wins", "Order received"), "order-wins")
        self.assertEqual(F.section_for("mergers-jvs", "Merger announced"), "mergers")


    def test_display_edition_uses_mapped_section_and_preserves_signed_text(self):
        categories = [
            ("financial-results", "Quarterly results announced", "other"),
            ("orders-and-contracts", "Company receives a major order", "order-wins"),
            ("acquisitions-and-mergers", "Company acquired a controlling stake", "acquisitions"),
            ("acquisitions-and-mergers", "Company announces merger", "mergers"),
            ("fundraising", "Company completes a QIP", "fundraising"),
            ("dividends-and-corporate-actions", "Board recommends dividend", "other"),
            ("insider-and-promoter-transactions", "Promoter share purchase disclosed", "insider-trading"),
            ("credit-ratings", "Credit rating upgraded", "credit-ratings"),
            ("management-changes", "New CEO appointed", "management-changes"),
            ("capex-and-expansion", "New plant expansion announced", "expansion-capex"),
            ("legal-and-regulatory", "Regulatory order received", "other"),
            ("bulk-and-block-deals", "Bulk deal disclosed", "bulk-deals"),
            ("bulk-and-block-deals", "Block deal disclosed", "block-deals"),
            ("bulk-and-block-deals", "Bulk and block deal disclosed", "other"),
            ("government-and-policy", "Government policy update", "other"),
            ("economy-and-markets", "Inflation data released", "other"),
            ("other-material-announcements", "Material announcement", "other"),
        ]
        env = {"payload": {"edition_date": "2026-12-18", "sequence": 1, "key_id": "k_0000000000000000",
                           "signed_at": "2026-12-18T12:00:00+05:30",
                           "items": [{"category": category, "position": n, "text": text}
                                     for n, (category, text, _) in enumerate(categories, 1)]},
               "payload_sha256": "0" * 64}
        shown = F.display_edition(env, "signed edition")
        self.assertEqual([item["section"] for item in shown["items"]], [expected for _, _, expected in categories])
        self.assertEqual([item["text"] for item in shown["items"]], [text for _, text, _ in categories])


class Tampering(unittest.TestCase):
    def setUp(self):
        self.t = load_trust_t(TRUST_A)

    def _edition_file(self, fdir, date):
        idx = json.loads((fdir / "v1" / "feed.json").read_text(encoding="utf-8"))
        e = next(x for x in idx["editions"] if x["edition_date"] == date)
        return fdir / e["path"], idx

    def test_changed_text_is_refused(self):
        with TempDir() as d:
            fdir = copy_feed("feed1", d)
            p, _ = self._edition_file(fdir, "2026-12-17")
            p.write_text(p.read_text(encoding="utf-8").replace("51%", "91%"), encoding="utf-8")
            with self.assertRaisesRegex(F.Refused, "payload_sha256 does not match"):
                F.check_feed(str(fdir), self.t, NOW)

    def test_changed_text_with_a_recomputed_hash_fails_the_signature(self):
        with TempDir() as d:
            fdir = copy_feed("feed1", d)
            p, idx = self._edition_file(fdir, "2026-12-17")
            env = json.loads(p.read_text(encoding="utf-8"))
            env["payload"]["items"][0]["text"] = env["payload"]["items"][0]["text"].replace("51%", "91%")
            env["payload_sha256"] = __import__("hashlib").sha256(F.canonical(env["payload"]).encode()).hexdigest()
            new = fdir / ("v1/editions/" + env["payload_sha256"] + ".json")
            new.write_text(F.canonical(env), encoding="utf-8")
            for e in idx["editions"]:
                if e["edition_date"] == "2026-12-17":
                    e["payload_sha256"], e["path"] = env["payload_sha256"], "v1/editions/" + env["payload_sha256"] + ".json"
            (fdir / "v1" / "feed.json").write_text(json.dumps(idx), encoding="utf-8")
            with self.assertRaisesRegex(F.Refused, "signature does not verify"):
                F.check_feed(str(fdir), self.t, NOW)

    def test_non_canonical_or_duplicate_key_files_are_refused(self):
        with TempDir() as d:
            fdir = copy_feed("feed1", d)
            p, _ = self._edition_file(fdir, "2026-12-16")
            text = p.read_text(encoding="utf-8")
            for bad in [text + "\n", text.replace('{"format"', '{ "format"', 1), text.replace('"version":1}', '"version":1,"version":1}')]:
                p.write_text(bad, encoding="utf-8")
                with self.assertRaisesRegex(F.Refused, "canonical"):
                    F.check_feed(str(fdir), self.t, NOW)

    def test_index_entry_mismatch_path_tricks_order_and_duplicates_are_refused(self):
        cases = {
            "path": lambda e: e[0].update(path="v1/editions/../../../etc/passwd"),
            "sha": lambda e: e[0].update(payload_sha256="0" * 64, path="v1/editions/" + "0" * 64 + ".json"),
            "sequence": lambda e: e[0].update(sequence=e[0]["sequence"] - 1),
            "order": lambda e: e.reverse(),
            "duplicate": lambda e: e.append(dict(e[0])),
        }
        for what, mutate in cases.items():
            with TempDir() as d:
                fdir = copy_feed("feed1", d)
                idx = json.loads((fdir / "v1" / "feed.json").read_text(encoding="utf-8"))
                mutate(idx["editions"])
                (fdir / "v1" / "feed.json").write_text(json.dumps(idx), encoding="utf-8")
                with self.assertRaises(F.Refused, msg=what):
                    F.check_feed(str(fdir), self.t, NOW)

    def test_paths_command_lists_only_checked_paths(self):
        with TempDir() as d:
            fdir = copy_feed("feed1", d)
            self.assertEqual(len(F.edition_paths((fdir / "v1" / "feed.json").read_text(encoding="utf-8"))), 2)
            idx = json.loads((fdir / "v1" / "feed.json").read_text(encoding="utf-8"))
            idx["editions"][0]["path"] = "https://evil.example/x.json"
            with self.assertRaises(F.Refused):
                F.edition_paths(json.dumps(idx))

    def test_missing_file_oversized_file_and_wrong_audience_index_are_refused(self):
        with TempDir() as d:
            fdir = copy_feed("feed1", d)
            p, _ = self._edition_file(fdir, "2026-12-16")
            p.unlink()
            with self.assertRaisesRegex(F.Refused, "missing"):
                F.check_feed(str(fdir), self.t, NOW)
        with TempDir() as d:
            fdir = copy_feed("feed1", d)
            p, _ = self._edition_file(fdir, "2026-12-16")
            p.write_bytes(b"x" * (F.MAX_EDITION_BYTES + 10))
            with self.assertRaisesRegex(F.Refused, "larger"):
                F.check_feed(str(fdir), self.t, NOW)
        with TempDir() as d:
            fdir = copy_feed("feed1", d)
            idx = json.loads((fdir / "v1" / "feed.json").read_text(encoding="utf-8"))
            idx["audience"] = "evil.example"
            (fdir / "v1" / "feed.json").write_text(json.dumps(idx), encoding="utf-8")
            with self.assertRaises(F.Refused):
                F.check_feed(str(fdir), self.t, NOW)

    def test_time_rules_future_signature_and_dates_too_far_ahead(self):
        with self.assertRaisesRegex(F.Refused, "signed in the future"):
            F.check_feed(feed("feed2"), self.t, NOW - dt.timedelta(hours=2))      # signed 1 h before NOW = in the future then
        with self.assertRaisesRegex(F.Refused, "too far ahead"):
            F.check_feed(feed("feed2"), self.t, NOW - dt.timedelta(days=3))
        later = F.check_feed(feed("feed2"), self.t, NOW + dt.timedelta(days=29))   # the 16th and 17th have left the 30-day window
        self.assertEqual([e["edition_date"] for e in later["editions"]], ["2026-12-18"])


class ReplayAndDecision(unittest.TestCase):
    def test_first_publication_then_correction_then_withdrawal(self):
        r1 = decide_t(TRUST_A, feed("feed1"), [("live site", "absent", None)], True, NOW)
        self.assertEqual(r1["decision"], "publish")
        r2 = decide_t(TRUST_A, feed("feed2"), live(F.canonical(r1["display"])), True, NOW)
        self.assertEqual(r2["decision"], "publish")
        e17 = next(e for e in r2["display"]["editions"] if e["edition_date"] == "2026-12-17")
        self.assertEqual(e17["sequence"], 1200)                                  # the correction replaced the 17th
        r3 = decide_t(TRUST_A, feed("feed3"), live(F.canonical(r2["display"])), True, NOW)
        self.assertEqual(r3["decision"], "publish")
        self.assertEqual([e["edition_date"] for e in r3["display"]["editions"]], ["2026-12-18", "2026-12-17"])   # 16th withdrawn

    def test_a_rolled_back_feed_is_refused_and_the_last_verified_news_is_kept(self):
        prev = snapshot("feed2")
        r = decide_t(TRUST_A, feed("feed-rollback"), live(prev), True, NOW)
        self.assertEqual(r["decision"], "carry-forward")
        self.assertTrue(any("older" in x for x in r["reasons"]))
        self.assertEqual(F.canonical(dict(r["display"], generated_at=None)), F.canonical(dict(json.loads(prev), generated_at=None)))

    def test_a_crafted_index_bringing_back_a_superseded_edition_is_refused(self):
        r = decide_t(TRUST_A, feed("feed-old-correction"), live(snapshot("feed2")), True, NOW)
        self.assertEqual(r["decision"], "carry-forward")
        self.assertTrue(any("went back to an older edition" in x for x in r["reasons"]))

    def test_any_refused_feed_keeps_the_last_verified_news(self):
        prev = snapshot("feed1")
        for name in ("feed-wrongkey", "feed-badtext", "feed-withdrawal-listed"):
            r = decide_t(TRUST_A, feed(name), live(prev), True, NOW)
            self.assertEqual(r["decision"], "carry-forward", name)
        with TempDir() as d:
            r = decide_t(TRUST_A, str(d / "nothing-fetched"), live(prev), True, NOW)
            self.assertEqual(r["decision"], "carry-forward")

    def test_unknown_replay_floor_accepts_nothing_new(self):
        r = decide_t(TRUST_A, feed("feed2"), [("live site", "error", None)], True, NOW)
        self.assertEqual((r["decision"], r["display"]), ("none", None))
        r = decide_t(TRUST_A, feed("feed2"), live('{"format":"something else"}'), True, NOW)
        self.assertEqual((r["decision"], r["display"]), ("none", None))

    def test_the_cache_anchor_covers_an_unreadable_live_site_and_the_newest_floor_wins(self):
        cache = ("build cache", "ok", snapshot("feed2"))
        r = decide_t(TRUST_A, feed("feed3"), [("live site", "error", None), cache], True, NOW)
        self.assertEqual(r["decision"], "publish")
        r = decide_t(TRUST_A, feed("feed-rollback"), [("live site", "ok", snapshot("feed1")), cache], True, NOW)
        self.assertEqual(r["decision"], "carry-forward")                         # floor = the newer (feed2) snapshot

    def test_a_tampered_previous_snapshot_is_not_trusted(self):
        prev = json.loads(snapshot("feed1"))
        prev["editions"][0]["items"][0]["text"] = "TEST injected text that was never signed (fictional)."
        r = decide_t(TRUST_A, feed("feed2"), live(F.canonical(prev)), True, NOW)
        self.assertEqual((r["decision"], r["display"]), ("none", None))
        self.assertTrue(any("does not match its signed edition" in x for x in r["reasons"]))

    def test_pinned_minimums_refuse_an_old_feed_at_first_start(self):
        t = json.loads(TRUST_A)
        t["min_feed_version"] = 5
        r = decide_t(json.dumps(t), feed("feed1"), [("live site", "absent", None)], True, NOW)
        self.assertEqual(r["decision"], "none")
        t["min_feed_version"], t["min_sequence"] = 1, 1150
        r = decide_t(json.dumps(t), feed("feed1"), [("live site", "absent", None)], True, NOW)
        self.assertEqual(r["decision"], "none")

    def test_bootstrap_minimums_taken_from_the_live_feed_accept_it_and_block_an_older_feed(self):
        """the documented bootstrap: min_feed_version = the feed's feed_version, min_sequence = its LOWEST edition sequence"""
        idx = json.loads((FIX / "feed2" / "v1" / "feed.json").read_text(encoding="utf-8"))
        t = json.loads(TRUST_A)
        t["min_feed_version"], t["min_sequence"] = idx["feed_version"], min(e["sequence"] for e in idx["editions"])
        self.assertEqual(decide_t(json.dumps(t), feed("feed2"), [("live site", "absent", None)], True, NOW)["decision"], "publish")
        self.assertEqual(decide_t(json.dumps(t), feed("feed-rollback"), [("live site", "absent", None)], True, NOW)["decision"], "none")
        t["min_sequence"] = idx["last_sequence"]                                # the WRONG choice refuses the older dates of a good feed
        self.assertEqual(decide_t(json.dumps(t), feed("feed2"), [("live site", "absent", None)], True, NOW)["decision"], "none")

    def test_bad_trust_files_mean_no_news(self):
        t = json.loads(TRUST_A)
        bads = [dict(t, feed_url="http://stocklens-news-feed-test.pages.dev"), dict(t, feed_url="https://x.pages.dev/v1"), dict(t, extra=1),
                dict(t, keys=[dict(t["keys"][0], key_id="k_0000000000000000")]), dict(t, keys=[]), dict(t, keys=[t["keys"][0], t["keys"][0]]),
                dict(t, audience="evil.example")]
        for b in bads:
            r = decide_t(json.dumps(b), feed("feed1"), [("live site", "absent", None)], True, NOW)
            self.assertEqual(r["decision"], "none", json.dumps(b)[:80])
        self.assertEqual(decide_t("", feed("feed1"), [], True, NOW)["decision"], "none")


class GateAndOutput(unittest.TestCase):
    def test_closed_gate_writes_nothing_and_removes_a_stale_file(self):
        with TempDir() as d:
            out = d / "out"
            out.mkdir()
            (out / F.DISPLAY_FILE).write_text("stale", encoding="utf-8")
            r = decide_t(TRUST_A, feed("feed1"), [("live site", "absent", None)], False, NOW)
            self.assertEqual(r["decision"], "publish")                           # verified (dry run) ...
            self.assertIsNone(F.write_display(r, str(out), False))               # ... but nothing is written
            self.assertFalse((out / F.DISPLAY_FILE).exists())

    def test_open_gate_writes_the_canonical_display_file(self):
        with TempDir() as d:
            r = decide_t(TRUST_A, feed("feed2"), [("live site", "absent", None)], True, NOW)
            p = F.write_display(r, str(d / "out"), True)
            text = Path(p).read_text(encoding="utf-8")
            self.assertEqual(text, F.canonical(json.loads(text)))
            self.assertEqual(F.check_display(text, load_trust_t(TRUST_A), NOW)["editions"], r["display"]["editions"])
            r0 = decide_t(TRUST_A, feed("feed-wrongkey"), [("live site", "absent", None)], True, NOW)
            self.assertIsNone(F.write_display(r0, str(d / "out"), True))       # "none" removes it
            self.assertFalse(Path(p).exists())

    def test_command_line_summary_has_no_news_text(self):
        with TempDir() as d:
            r = subprocess.run(["python3", "-m", "news_feed.edition_feed", "decide", "--trust", str(FIX / "trust-test-key-A.json"), "--feed-dir", feed("feed2"),
                                "--previous-status", "absent", "--display-approved", "true", "--out", str(d / "out"), "--now", NOW.isoformat(), "--allow-test-keys"],
                               cwd=str(ROOT), capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            s = json.loads(r.stdout)
            self.assertEqual((s["decision"], s["editions"], s["written"]), ("publish", 3, True))
            self.assertNotIn("TEST", r.stdout + r.stderr)


class PageView(unittest.TestCase):
    def test_the_news_page_shows_the_signed_editions_safely(self):
        """runs tests/test_news_editions_view.js (the page module against the real display file); skipped where Node is not installed"""
        if shutil.which("node") is None:
            self.skipTest("node is not installed here")
        r = subprocess.run(["node", "tests/test_news_editions_view.js"], cwd=str(ROOT), capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])
        self.assertIn("News editions view tests passed", r.stdout)


class TestKeysNeverTrustedInProduction(unittest.TestCase):
    def test_every_known_test_key_is_refused_by_default(self):
        for text in (TRUST_A, TRUST_B):
            with self.assertRaisesRegex(F.Refused, "is a TEST key"):
                F.load_trust(text)
            r = F.decide(text, feed("feed1"), [("live site", "absent", None)], True, NOW)
            self.assertEqual((r["decision"], r["display"]), ("none", None))
            self.assertIn("TEST key", r["reasons"][0])
        t = json.loads(TRUST_A)
        t["keys"] = t["keys"] + json.loads(TRUST_B)["keys"]
        with self.assertRaisesRegex(F.Refused, "TEST key"):
            F.load_trust(json.dumps(t))

    def test_the_command_line_refuses_test_keys_unless_told_otherwise(self):
        with TempDir() as d:
            args = ["python3", "-m", "news_feed.edition_feed", "decide", "--trust", str(FIX / "trust-test-key-A.json"), "--feed-dir", feed("feed2"),
                    "--previous-status", "absent", "--display-approved", "true", "--out", str(d / "out"), "--now", NOW.isoformat()]
            r = subprocess.run(args, cwd=str(ROOT), capture_output=True, text=True, timeout=120)
            s = json.loads(r.stdout)
            self.assertEqual((s["decision"], s["written"]), ("none", False))
            self.assertFalse((d / "out" / F.DISPLAY_FILE).exists())

    def test_the_list_covers_every_key_id_in_this_repository_and_matches_the_news_repository(self):
        import re
        found = {}
        for p in ROOT.rglob("*"):
            if not p.is_file() or any(part in (".git", "node_modules", "_site", "out", "data", "cache") for part in p.relative_to(ROOT).parts):
                continue
            if p.suffix not in (".py", ".js", ".mjs", ".json", ".md", ".yml", ".sh", ".html", ".txt"):
                continue
            if str(p.relative_to(ROOT)) in ("news_feed_trust.json", "news_trust.json"):      # the production trust files pin the REAL keys
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for m in re.findall(r"\bk_[0-9a-f]{16}\b", text):
                found.setdefault(m, str(p.relative_to(ROOT)))
        unknown = {k: v for k, v in found.items() if k not in F.KNOWN_TEST_KEYS}
        self.assertEqual(unknown, {}, "key ids committed in this repository must all be known TEST keys "
                                      "(production keys appear only in the root trust files news_feed_trust.json / news_trust.json)")
        self.assertEqual(set(F.KNOWN_TEST_KEYS), {"k_ff67c915e6b1ec5a", "k_4454734b0af33266", "k_b4d2335616e22447", "k_a9c01a956cfd0deb",
                                                  "k_b23562049910c864", "k_8dc556063a5a003e", "k_7171f8643f373959", "k_0000000000000000"})

    def test_production_paths_never_allow_test_keys(self):
        for rel in ("news_feed/ci/feed_step.sh", ".github/workflows/update.yml", ".github/workflows/market_data.yml", ".github/workflows/publish_site_only.yml"):
            self.assertNotIn("allow-test-keys", (ROOT / rel).read_text(encoding="utf-8"), rel)
            self.assertNotIn("allow_test_keys", (ROOT / rel).read_text(encoding="utf-8"), rel)


class StepScriptAndRepositoryState(unittest.TestCase):
    def test_step_is_dormant_without_the_trust_file(self):
        # Simulate a fresh checkout without the optional trust file in an isolated temporary repo.
        # The real repository now intentionally contains its production trust file.
        with TempDir() as d:
            repo = d / "repo"
            script = repo / "news_feed" / "ci" / "feed_step.sh"
            script.parent.mkdir(parents=True)
            shutil.copy2(ROOT / "news_feed" / "ci" / "feed_step.sh", script)
            site = d / "_site"
            out = site / "out"
            out.mkdir(parents=True)
            (out / F.DISPLAY_FILE).write_text("stale", encoding="utf-8")
            r = subprocess.run(["bash", str(script), str(site)], capture_output=True, text=True, timeout=60,
                               env=dict(os.environ, NEWS_PUBLIC_DISPLAY_APPROVED="true"))
            self.assertEqual(r.returncode, 0)
            self.assertIn("not set up", r.stdout)
            self.assertFalse((out / F.DISPLAY_FILE).exists())

    def test_step_fetches_https_only_with_limits_and_never_fails_the_build(self):
        s = (ROOT / "news_feed" / "ci" / "feed_step.sh").read_text(encoding="utf-8")
        self.assertIn("--proto '=https'", s)
        self.assertIn("--max-filesize", s)
        self.assertIn("--max-redirs 0", s)
        self.assertNotRegex(s, r"\beval\b|\bsource\b|\| *(ba)?sh\b")
        self.assertTrue(s.rstrip().endswith("exit 0"))

    def test_no_test_key_is_pinned_in_production_and_display_is_enabled_only_for_signed_editions(self):
        test_ids = {k["key_id"] for t in (TRUST_A, TRUST_B) for k in json.loads(t)["keys"]}
        for p in ROOT.glob("*.json"):
            text = p.read_text(encoding="utf-8", errors="replace")
            for k in test_ids:
                self.assertNotIn(k, text, p.name)
        for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
            text = wf.read_text(encoding="utf-8")
            expected = 1 if wf.name in ("update.yml", "market_data.yml") else 0
            self.assertEqual(text.count('NEWS_PUBLIC_DISPLAY_APPROVED: "true"'), expected, wf.name)


if __name__ == "__main__":
    unittest.main()
