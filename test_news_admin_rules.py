"""
Offline tests: news_admin rules - NSE symbol verification, category suggestions, the copy check, summary validation,
the rights status and duplicate detection.
"""
import json
import os
import unittest

from news_admin import categories as C
from news_admin import duplicates as D
from news_admin import rights as R
from news_admin import symbols as S
from news_admin import text as T

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "fixtures", "news_admin")
DIRECTORY = S.Directory.load(os.path.join(FIX, "stock_directory_sample.json"))


class DirectoryTests(unittest.TestCase):
    def test_exact_symbol_verifies(self):
        r = DIRECTORY.resolve(" lt ")
        self.assertEqual(r["status"], "verified")
        self.assertEqual(r["company"], {"symbol": "LT", "isin": "INE018A01030", "name": "LARSEN & TOUBRO LTD."})

    def test_symbols_with_ampersand_and_hyphen(self):
        self.assertEqual(DIRECTORY.resolve("M&M")["status"], "verified")
        self.assertEqual(DIRECTORY.resolve("bajaj-auto")["company"]["symbol"], "BAJAJ-AUTO")

    def test_isin_verifies_and_conflicts_are_blocking(self):
        self.assertEqual(DIRECTORY.resolve("", "INE467B01029")["company"]["symbol"], "TCS")
        r = DIRECTORY.resolve("INFY", "INE467B01029")
        self.assertEqual(r["status"], "conflict")
        self.assertTrue(any("symbol_isin_conflict" in p for p in r["problems"]))

    def test_an_unknown_symbol_never_verifies(self):
        r = DIRECTORY.resolve("TCSS", name="")
        self.assertEqual(r["status"], "not_found")
        self.assertIsNone(r["company"])
        self.assertTrue(r["problems"])

    def test_a_name_alone_gives_candidates_never_a_verification(self):
        r = DIRECTORY.resolve("", "", "Tata Consultancy Services Limited")
        self.assertEqual(r["status"], "candidates")
        self.assertIsNone(r["company"])
        self.assertEqual(r["candidates"][0]["symbol"], "TCS")
        self.assertLessEqual(len(r["candidates"]), S.MAX_CANDIDATES)

    def test_truncated_directory_names_still_match(self):
        r = DIRECTORY.resolve("", "", "21st Century Management Services Limited")
        self.assertEqual(r["candidates"][0]["symbol"], "21STCENMGM")

    def test_candidate_ranking(self):
        self.assertEqual(DIRECTORY.candidates("Hindustan Aeronautics Ltd")[0]["symbol"], "HAL")
        self.assertEqual(DIRECTORY.candidates("Bajaj Finserv")[0]["symbol"], "BAJAJFINSV")
        self.assertEqual(DIRECTORY.candidates("Limited"), [])
        self.assertEqual(DIRECTORY.candidates("Completely Unrelated Widgets"), [])

    def test_market_wide_only_for_headlines(self):
        self.assertEqual(DIRECTORY.resolve("Market-wide", market_wide_allowed=True)["status"], "market_wide")
        self.assertEqual(DIRECTORY.resolve("", market_wide_allowed=True)["status"], "market_wide")
        r = DIRECTORY.resolve("market-wide", market_wide_allowed=False)
        self.assertEqual(r["status"], "missing")
        self.assertTrue(any("symbol_required" in p for p in r["problems"]))

    def test_unknown_symbol_with_known_isin_offers_the_isin_company(self):
        r = DIRECTORY.resolve("TATA", "INE081A01020")
        self.assertEqual(r["status"], "candidates")
        self.assertEqual(r["candidates"][0]["symbol"], "TATASTEEL")

    def test_the_directory_must_be_well_formed(self):
        with self.assertRaises(S.DirectoryError):
            S.Directory.from_doc({"schema_version": 2, "kind": "stock_directory", "symbols": []})
        with self.assertRaises(S.DirectoryError):
            S.Directory([{"symbol": "TCS", "isin": "INE467B01029"}])
        with self.assertRaises(S.DirectoryError):
            S.Directory([{"symbol": "TCS", "isin": "BAD", "name": "x"}])
        with self.assertRaises(S.DirectoryError):
            S.Directory([])
        with self.assertRaises(S.DirectoryError):
            S.Directory.load(os.path.join(FIX, "does_not_exist.json"))

    def test_the_fixture_is_a_real_directory_subset(self):
        with open(os.path.join(FIX, "stock_directory_sample.json"), encoding="utf-8") as f:
            doc = json.load(f)
        self.assertEqual(len(DIRECTORY), len(doc["symbols"]))
        self.assertEqual(doc["built_on"], "2026-10-10")


class CategoryTests(unittest.TestCase):
    def test_fourteen_distinct_categories(self):
        self.assertEqual(len(C.CATEGORIES), 14)
        self.assertEqual(len(set(C.CATEGORIES)), 14)
        self.assertIn("Other Material Announcements", C.CATEGORIES)

    def test_every_rule_names_a_known_category_and_compiles(self):
        for cat, rid, _ in C.RULES:
            self.assertIn(cat, C.CATEGORIES)
        self.assertEqual(len({rid for _, rid, _ in C.RULES}), len(C.RULES))

    def test_one_example_per_rule(self):
        examples = {
            "results_words": "Financial results for the quarter ended September 30",
            "order_words": "Award of Order / Receipt of Order",
            "acquisition_words": "Acquisition of 51% stake in a subsidiary",
            "fundraise_words": "Board approves QIP of up to Rs 2,000 crore",
            "corporate_action_words": "Record date for interim dividend",
            "insider_words": "Disclosure under Regulation 31 - creation of pledge",
            "rating_words": "CRISIL reaffirms credit rating",
            "management_words": "Change in Directors/KMP - appointment of CFO",
            "capex_words": "Commissioning of new plant at Hosur",
            "legal_words": "Receipt of show cause notice from SEBI",
            "deal_words": "Promoter group buys shares in a block deal",
            "policy_words": "Cabinet approves trade policy changes",
            "economy_words": "CPI inflation eases in November",
        }
        self.assertEqual(set(examples), {rid for _, rid, _ in C.RULES})
        for cat, rid, _ in C.RULES:
            with self.subTest(rule=rid):
                got = C.suggest("business_market_headlines", examples[rid])
                self.assertIn({"category": cat, "rule": rid}, got)

    def test_fallbacks_per_stream(self):
        self.assertEqual(C.suggest("corporate_announcements", "General updates"), [{"category": "Other Material Announcements", "rule": "fallback"}])
        self.assertEqual(C.suggest("business_market_headlines", "Something happened"), [{"category": "Economy and Markets", "rule": "fallback"}])

    def test_a_filing_naming_a_ministry_customer_is_not_policy_news(self):
        got = [s["category"] for s in C.suggest("corporate_announcements", "Receipt Of Order", "order from the Ministry of Defence")]
        self.assertEqual(got, ["Orders and Contracts"])

    def test_more_than_one_category(self):
        got = [s["category"] for s in C.suggest("corporate_announcements", "Order received; new plant to be commissioned for capacity expansion")]
        self.assertEqual(got, ["Orders and Contracts", "Capex and Expansion"])

    def test_owner_labels_and_aliases(self):
        self.assertEqual(C.parse_list("Orders; capex | Results, orders"), (["Orders and Contracts", "Capex and Expansion", "Financial Results"], []))
        self.assertEqual(C.parse_list("Gossip"), ([], ["Gossip"]))
        self.assertEqual(C.canonical("economy and markets"), "Economy and Markets")

    def test_routine_filings_are_tagged(self):
        self.assertTrue(C.is_routine("Closure of Trading Window"))
        self.assertTrue(C.is_routine("Copy of Newspaper Publication"))
        self.assertFalse(C.is_routine("Award of Order"))


class CopyCheckTests(unittest.TestCase):
    SOURCE = ("The Company has received a Letter of Award from a state power utility for setting up a 500 MW solar project "
              "on an engineering, procurement and construction basis.")

    def test_eight_consecutive_words_are_flagged(self):
        own = "Company says it has received a Letter of Award from a state power utility."
        runs = T.copied_runs(own, self.SOURCE)
        self.assertEqual(len(runs), 1)
        self.assertIn("received a letter of award from a state power utility", runs[0])

    def test_seven_consecutive_words_are_not(self):
        own = "It has received a Letter of Award from one state utility."   # 7 shared words in a row
        self.assertEqual(T.copied_runs(own, self.SOURCE), [])

    def test_case_and_punctuation_do_not_hide_copying(self):
        own = "RECEIVED A LETTER OF AWARD -- FROM A STATE, POWER UTILITY!"
        self.assertTrue(T.copied_runs(own, self.SOURCE))

    def test_two_separate_copied_runs(self):
        own = ("received a letter of award from a state power utility and also "
               "the project on an engineering procurement and construction basis it said")
        self.assertEqual(len(T.copied_runs(own, self.SOURCE)), 2)

    def test_no_source_text_means_nothing_to_compare(self):
        self.assertEqual(T.copied_runs("anything at all with many many words in it here", ""), [])


class SummaryTests(unittest.TestCase):
    def test_good_summaries(self):
        self.assertEqual(T.summary_problems("The company said it won an order from a state utility."), [])
        self.assertEqual(T.summary_problems("Line one of the summary.\nLine two of the summary."), [])
        self.assertEqual(T.summary_problems("x" * T.MAX_SUMMARY), [])

    def test_bad_summaries(self):
        cases = {
            "": "summary_missing",
            "too short": "summary_too_short",
            "x" * (T.MAX_SUMMARY + 1): "summary_too_long",
            "one line here ok\ntwo line here ok\nthree": "summary_too_many_lines",
            "first line of text\n\nsecond line": "summary_blank_line",
            "The company <b>won</b> an order from a utility.": "summary_has_html",
            "The company won an order &amp; more from a utility.": "summary_has_html",
            "The company won an order; see https://x.example for details.": "summary_has_link",
            "The company won an order\x07 from a utility today.": "summary_has_control_characters",
        }
        for text, word in cases.items():
            with self.subTest(text=text[:30]):
                self.assertTrue(any(p.startswith(word) for p in T.summary_problems(text)), T.summary_problems(text))

    def test_headline_checks(self):
        self.assertEqual(T.headline_problems("L&T wins an order"), [])
        self.assertIn("headline_missing", T.headline_problems(""))
        self.assertTrue(T.headline_problems("x" * (T.MAX_HEADLINE + 1)))
        self.assertTrue(T.headline_problems("<script>alert(1)</script>"))

    def test_formula_characters(self):
        self.assertTrue(T.starts_like_formula("=1+1"))
        self.assertTrue(T.starts_like_formula("@SUM(A1)"))
        self.assertFalse(T.starts_like_formula("-3.5%"))
        self.assertFalse(T.starts_like_formula("Plain"))


class RightsTests(unittest.TestCase):
    def test_defaults_by_source(self):
        cases = [
            ("exchange_filing", "https://nsearchives.nseindia.com/corporate/x.pdf", "NSE", R.REVIEW, "nse"),
            ("exchange_filing", "https://www.bseindia.com/xml-data/x.pdf", "BSE", R.REVIEW, "bse"),
            ("media", "https://www.livemint.com/markets/x", "Mint", R.REVIEW, "media"),
            ("government_regulator", "https://www.sebi.gov.in/media/press-releases/x.html", "SEBI", R.REVIEW, "sebi"),
            ("government_regulator", "https://www.rbi.org.in/x", "RBI", R.REVIEW, "government"),
            ("government_regulator", "https://pib.gov.in/PressReleasePage.aspx?PRID=1", "PIB", R.CLEAR, "pib"),
            ("company_release", "https://www.infosys.com/newsroom/x.html", "Infosys", R.CLEAR, "company"),
            ("company_release", "https://nsearchives.nseindia.com/corporate/x.pdf", "Infosys", R.REVIEW, "nse"),
            ("company_release", "https://www.moneycontrol.com/news/x", "Infosys", R.REVIEW, "media"),
        ]
        for st, url, name, status, fam in cases:
            with self.subTest(url=url, type=st):
                a = R.assess(st, url, name)
                self.assertEqual((a["status"], a["family"]), (status, fam))
                self.assertTrue(a["terms_note"])

    def test_pib_named_but_hosted_elsewhere_is_not_clear(self):
        self.assertEqual(R.assess("government_regulator", "https://example.org/pib-copy", "PIB")["status"], R.REVIEW)

    def test_blocked_reasons(self):
        cases = [
            (("media", "https://www.livemint.com/x", ""), "attribution_missing"),
            (("media", "", "Mint"), "link_missing"),
            (("media", "http://www.livemint.com/x", "Mint"), "link_not_https"),
            (("media", "https://bit.ly/abc", "Mint"), "link_not_original"),
            (("media", "https://www.google.com/url?q=https://x", "Mint"), "link_not_original"),
            (("media", "https://user:pw@www.livemint.com/x", "Mint"), "link_has_credentials"),
            (("media", "https://localhost/x", "Mint"), "link_has_no_host"),
        ]
        for args, word in cases:
            with self.subTest(word=word):
                a = R.assess(*args)
                self.assertEqual(a["status"], R.BLOCKED)
                self.assertTrue(any(r.startswith(word) for r in a["reasons"]), a["reasons"])

    def test_copy_problems_block(self):
        a = R.assess("government_regulator", "https://pib.gov.in/x", "PIB", copy_problems=["copy_check_summary: ..."])
        self.assertEqual(a["status"], R.BLOCKED)

    def test_the_owner_can_downgrade_but_never_upgrade(self):
        self.assertEqual(R.assess("government_regulator", "https://pib.gov.in/x", "PIB", downgrade=True)["status"], R.REVIEW)
        self.assertEqual(R.assess("media", "https://www.livemint.com/x", "Mint", downgrade=True)["status"], R.REVIEW)
        import inspect
        self.assertNotIn("upgrade", inspect.signature(R.assess).parameters)

    def test_manual_entry_alone_never_makes_an_item_clear(self):
        # an unknown host with an unknown source type is Review, whatever it is called
        self.assertEqual(R.assess("media", "https://unknown-blog.example/x", "Official")["status"], R.REVIEW)


class DuplicateTests(unittest.TestCase):
    def item(self, id_, url, headline, sym, when):
        return {"id": id_, "source_url": url, "headline": headline, "company": {"symbol": sym} if sym else None,
                "market_wide": sym is None, "published_at": when}

    def test_same_link_any_date(self):
        a = self.item("a", "https://www.livemint.com/x/?utm_source=tw#top", "One", "TCS", "2026-12-11")
        b = self.item("b", "https://livemint.com/x", "Two", "INFY", "2025-01-01")
        self.assertEqual(D.find(a, [b]), [{"id": "b", "reason": "same_link"}])

    def test_same_symbol_and_headline_within_three_days(self):
        a = self.item("a", "https://x.example/1", "L&T wins order!", "LT", "2026-12-11T10:00:00+05:30")
        b = self.item("b", "https://x.example/2", "l&t WINS order", "LT", "2026-12-08")
        c = self.item("c", "https://x.example/3", "L&T wins order", "LT", "2026-12-07")
        d = self.item("d", "https://x.example/4", "L&T wins order", "TCS", "2026-12-11")
        self.assertEqual([x["id"] for x in D.find(a, [b, c, d])], ["b"])

    def test_market_wide_headlines_compare_with_each_other(self):
        a = self.item("a", "https://x.example/1", "Rupee firms", None, "2026-12-11")
        b = self.item("b", "https://x.example/2", "Rupee firms", None, "2026-12-12")
        self.assertEqual(len(D.find(a, [b])), 1)

    def test_an_item_is_not_its_own_duplicate(self):
        a = self.item("a", "https://x.example/1", "x", "TCS", "2026-12-11")
        self.assertEqual(D.find(a, [a]), [])

    def test_url_normalisation_keeps_meaningful_query(self):
        self.assertNotEqual(D.normalise_url("https://www.bseindia.com/a?scripcd=500114"), D.normalise_url("https://www.bseindia.com/a?scripcd=500325"))
        self.assertEqual(D.normalise_url("HTTPS://WWW.Example.com:443/a/"), D.normalise_url("https://example.com/a"))


if __name__ == "__main__":
    unittest.main()
