"""
Offline tests: news_admin processing (draft -> pending item), the internal item check, the publishability check, the public record and
its strict validator, and the JSON Schema file. Also end-to-end runs of every fixture through parsing and processing.
"""
import copy
import datetime as dt
import json
import os
import unittest

from news_admin import SCHEMA_VERSION
from news_admin import parsing as P
from news_admin import process as Q
from news_admin import rights as R
from news_admin import schema as SC
from news_admin import symbols as S
from news_admin.categories import CATEGORIES

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "fixtures", "news_admin")
DIRECTORY = S.Directory.load(os.path.join(FIX, "stock_directory_sample.json"))
NOW = dt.datetime(2026, 12, 12, 0, 10, tzinfo=Q.IST)


def draft(**kw):
    d = {k: "" for k in P.DRAFT_KEYS}
    d.update(published_at="2026-12-11T17:05:00+05:30", origin={"input": "form", "row": 1}, warnings=[])
    d.update(kw)
    return d


def good_announcement(**kw):
    base = dict(kind="exchange_announcement", symbol="LT", headline="L&T receives a significant order for a power project",
                summary="Larsen & Toubro said it received a significant-category order from a domestic power utility.",
                source_name="NSE", source_url="https://nsearchives.nseindia.com/corporate/LT_11122026_Order.pdf")
    base.update(kw)
    return draft(**base)


def good_headline(**kw):
    base = dict(kind="media_news", symbol="", headline="Rupee firms as foreign inflows rise",
                summary="The rupee strengthened against the dollar, helped by fresh foreign portfolio inflows, the report said.",
                source_name="Example Business Daily", source_url="https://www.livemint.com/markets/example-rupee-story",
                source_headline="Rupee gains 20 paise against US dollar in early trade")
    base.update(kw)
    return draft(**base)


def approved(item, ticked=True):
    it = copy.deepcopy(item)
    it["state"] = "approved"
    it["approved_at"] = "2026-12-12T00:25:00+05:30"
    if ticked and it["rights"]["status"] == R.REVIEW:
        it["rights_review"] = {"ticked": True, "at": "2026-12-12T00:20:00+05:30", "note": ""}
    return it


class PrepareTests(unittest.TestCase):
    def test_a_good_announcement(self):
        it = Q.prepare(good_announcement(), DIRECTORY, now=NOW)
        self.assertEqual(SC.check_item(it), [])
        self.assertEqual(it["problems"], [])
        self.assertEqual(it["state"], "pending")
        self.assertEqual((it["stream"], it["source_type"]), ("corporate_announcements", "exchange_filing"))
        self.assertEqual(it["symbol_status"], "verified")
        self.assertEqual(it["company"]["symbol"], "LT")
        self.assertEqual(it["categories"], ["Orders and Contracts"])
        self.assertEqual(it["rights"]["status"], R.REVIEW)
        self.assertEqual(it["added_at"], "2026-12-12T00:10:00+05:30")
        self.assertTrue(it["time_known"])

    def test_kind_to_stream_mapping(self):
        want = {"exchange_announcement": ("corporate_announcements", "exchange_filing"),
                "company_press_release": ("corporate_announcements", "company_release"),
                "official_press_release": ("business_market_headlines", "government_regulator"),
                "media_news": ("business_market_headlines", "media")}
        for kind, pair in want.items():
            with self.subTest(kind=kind):
                it = Q.prepare(good_announcement(kind=kind), DIRECTORY, now=NOW)
                self.assertEqual((it["stream"], it["source_type"]), pair)

    def test_announcements_need_a_verified_symbol(self):
        for sym, word in (("", "symbol_required"), ("NOTREAL", "symbol_not_in_directory"), ("market-wide", "symbol_required")):
            with self.subTest(sym=sym):
                it = Q.prepare(good_announcement(symbol=sym), DIRECTORY, now=NOW)
                self.assertTrue(any(p.startswith(word) for p in it["problems"]), it["problems"])

    def test_a_company_name_only_asks_the_owner_to_pick(self):
        it = Q.prepare(good_announcement(symbol="", company="Titan Company Ltd"), DIRECTORY, now=NOW)
        self.assertEqual(it["symbol_status"], "candidates")
        self.assertEqual(it["symbol_candidates"][0]["symbol"], "TITAN")
        self.assertTrue(any(p.startswith("pick_company") for p in it["problems"]))

    def test_headlines_may_be_market_wide(self):
        it = Q.prepare(good_headline(), DIRECTORY, now=NOW)
        self.assertEqual(it["problems"], [])
        self.assertTrue(it["market_wide"])
        self.assertIsNone(it["company"])
        self.assertEqual(it["symbol_status"], "market_wide")

    def test_a_headline_with_an_unknown_symbol_is_blocked_not_silently_market_wide(self):
        it = Q.prepare(good_headline(symbol="NOTREAL"), DIRECTORY, now=NOW)
        self.assertTrue(any(p.startswith("symbol_not_in_directory") for p in it["problems"]))

    def test_media_headline_must_be_the_owners_own(self):
        it = Q.prepare(good_headline(headline="", source_headline="Rupee gains 20 paise"), DIRECTORY, now=NOW)
        self.assertTrue(any(p.startswith("headline_own_wording_needed") for p in it["problems"]))
        it = Q.prepare(good_headline(headline="Rupee gains 20 paise!", source_headline="Rupee gains 20 paise"), DIRECTORY, now=NOW)
        self.assertEqual(it["rights"]["status"], R.BLOCKED)
        self.assertTrue(any("identical to the publisher" in p for p in it["problems"]))

    def test_exchange_subject_may_be_used_as_the_headline(self):
        it = Q.prepare(good_announcement(headline="", source_headline="Award of Order / Receipt of Order"), DIRECTORY, now=NOW)
        self.assertEqual(it["headline"], "Award of Order / Receipt of Order")
        self.assertEqual(it["problems"], [])

    def test_copy_check_blocks(self):
        src = ("The Company has received a Letter of Award from a state power utility for setting up a 500 MW solar project on an "
               "engineering, procurement and construction basis.")
        it = Q.prepare(good_announcement(source_text=src, summary="L&T has received a Letter of Award from a state power utility for solar."),
                       DIRECTORY, now=NOW)
        self.assertEqual(it["rights"]["status"], R.BLOCKED)
        self.assertTrue(any(p.startswith("copy_check_summary") for p in it["problems"]))

    def test_summary_is_never_generated(self):
        it = Q.prepare(good_announcement(summary=""), DIRECTORY, now=NOW)
        self.assertEqual(it["summary"], "")
        self.assertTrue(any(p.startswith("summary_missing") for p in it["problems"]))

    def test_categories_owner_list_wins_and_unknown_labels_block(self):
        it = Q.prepare(good_announcement(categories="Capex; Orders"), DIRECTORY, now=NOW)
        self.assertEqual(it["categories"], ["Capex and Expansion", "Orders and Contracts"])
        self.assertEqual(it["category_suggestions"], [{"category": "Orders and Contracts", "rule": "order_words"}])
        it = Q.prepare(good_announcement(categories="Hot tip"), DIRECTORY, now=NOW)
        self.assertTrue(any(p.startswith("category_not_known") for p in it["problems"]))

    def test_publication_time_rules(self):
        it = Q.prepare(good_announcement(published_at=None), DIRECTORY, now=NOW)
        self.assertTrue(any(p.startswith("publication_date_missing") for p in it["problems"]))
        it = Q.prepare(good_announcement(published_at="2026-12-12T09:00:00+05:30"), DIRECTORY, now=NOW)
        self.assertTrue(any(p.startswith("publication_in_future") for p in it["problems"]))
        it = Q.prepare(good_announcement(published_at="2026-12-12"), DIRECTORY, now=NOW)
        self.assertEqual(it["problems"], [])                                    # today, date only
        self.assertFalse(it["time_known"])
        it = Q.prepare(good_announcement(published_at="2025-06-01"), DIRECTORY, now=NOW)
        self.assertTrue(any(w.startswith("old_item") for w in it["warnings"]))

    def test_status_words_and_orders_are_not_revenue(self):
        it = Q.prepare(good_announcement(source_text="The Board approved the proposed acquisition, subject to shareholder approval.",
                                         headline="L&T board clears a stake purchase",
                                         summary="L&T has completed the acquisition of a stake in a power firm, the filing said.",
                                         categories="Acquisitions"), DIRECTORY, now=NOW)
        self.assertTrue(any(w.startswith("status_word") for w in it["warnings"]))
        it = Q.prepare(good_announcement(summary="L&T booked new revenue of Rs 1,000 crore from a power utility order."), DIRECTORY, now=NOW)
        self.assertTrue(any(w.startswith("order_not_revenue") for w in it["warnings"]))

    def test_duplicates_within_a_batch_and_against_existing(self):
        items = Q.prepare_all([good_announcement(), good_announcement(source_url="https://nsearchives.nseindia.com/corporate/other.pdf")],
                              DIRECTORY, now=NOW)
        self.assertEqual(items[0]["duplicates"], [])
        self.assertEqual(items[1]["duplicates"][0]["id"], items[0]["id"])
        again = Q.prepare(good_announcement(), DIRECTORY, existing=items, now=NOW)
        self.assertEqual(again["id"], items[0]["id"])                           # same id: a re-paste cannot make a silent second record
        self.assertEqual([d["id"] for d in again["duplicates"]], [items[1]["id"]])

    def test_id_is_stable_and_shaped(self):
        a = Q.item_id("media_news", "https://www.livemint.com/x/?utm_source=a", "2026-12-11T10:00:00+05:30", "Rupee firms")
        b = Q.item_id("media_news", "https://livemint.com/x", "2026-12-11", "rupee FIRMS")
        self.assertEqual(a, b)
        self.assertRegex(a, SC.ID_RE)

    def test_over_long_source_text_cannot_reach_processing(self):
        with self.assertRaises(ValueError):
            Q.prepare(good_announcement(source_text="x" * 1001), DIRECTORY, now=NOW)

    def test_rights_downgrade(self):
        it = Q.prepare(good_headline(kind="official_press_release", source_name="PIB", source_url="https://pib.gov.in/PressReleasePage.aspx?PRID=1"),
                       DIRECTORY, now=NOW)
        self.assertEqual(it["rights"]["status"], R.CLEAR)
        it = Q.prepare(good_headline(kind="official_press_release", source_name="PIB", source_url="https://pib.gov.in/PressReleasePage.aspx?PRID=1"),
                       DIRECTORY, now=NOW, rights_downgrade=True)
        self.assertEqual(it["rights"]["status"], R.REVIEW)


class ApprovalGateTests(unittest.TestCase):
    def test_review_items_need_the_tick(self):
        it = Q.prepare(good_announcement(), DIRECTORY, now=NOW)
        ok, why = Q.can_approve(it)
        self.assertFalse(ok)
        self.assertTrue(any(w.startswith("rights_review_needed") for w in why))
        self.assertEqual(Q.can_approve(it, review_ticked=True), (True, []))

    def test_clear_items_approve_without_the_tick(self):
        it = Q.prepare(good_headline(kind="official_press_release", source_name="PIB", source_url="https://pib.gov.in/PressReleasePage.aspx?PRID=1"),
                       DIRECTORY, now=NOW)
        self.assertEqual(Q.can_approve(it), (True, []))

    def test_blocking_problems_win_over_the_tick(self):
        it = Q.prepare(good_announcement(summary=""), DIRECTORY, now=NOW)
        self.assertFalse(Q.can_approve(it, review_ticked=True)[0])


class PublishTests(unittest.TestCase):
    def test_only_approved_items_with_a_rights_tick_are_publishable(self):
        it = Q.prepare(good_announcement(), DIRECTORY, now=NOW)
        self.assertTrue(any(p.startswith("not_approved") for p in SC.publish_problems(it)))
        self.assertIn("rights_review_not_ticked", SC.publish_problems(approved(it, ticked=False)))
        self.assertEqual(SC.publish_problems(approved(it), "2026-12-12T00:30:00+05:30"), [])

    def test_rejected_and_withdrawn_items_are_not_publishable(self):
        it = approved(Q.prepare(good_announcement(), DIRECTORY, now=NOW))
        for state in ("pending", "rejected", "withdrawn"):
            with self.subTest(state=state):
                x = dict(it, state=state, rejection_reason="not needed" if state == "rejected" else None)
                self.assertTrue(any(p.startswith("not_approved") for p in SC.publish_problems(x)))

    def test_an_item_with_problems_is_not_publishable_even_if_marked_approved(self):
        it = approved(Q.prepare(good_announcement(summary=""), DIRECTORY, now=NOW))
        self.assertTrue(any(p.startswith("has_blocking_problems") for p in SC.publish_problems(it)))

    def test_the_public_record_holds_only_public_fields(self):
        it = approved(Q.prepare(good_announcement(source_text="private pasted text", note="my private note"), DIRECTORY, now=NOW))
        rec = SC.public_record(it, "2026-12-12T00:30:00+05:30")
        self.assertEqual(tuple(rec), SC.PUBLIC_FIELDS)
        self.assertEqual(SC.validate_public(rec), [])
        blob = json.dumps(rec)
        for secret in ("private pasted text", "my private note", "rights", "terms", "origin", "warnings"):
            self.assertNotIn(secret, blob)
        self.assertEqual(rec["symbol"], "LT")
        self.assertEqual(rec["company"], "LARSEN & TOUBRO LTD.")
        self.assertEqual(rec["url"], "https://nsearchives.nseindia.com/corporate/LT_11122026_Order.pdf")

    def test_public_and_private_field_lists_do_not_overlap(self):
        self.assertEqual(set(SC.PUBLIC_FIELDS) & set(SC.PRIVATE_ONLY), set())

    def test_the_validator_refuses_private_and_unknown_fields(self):
        it = approved(Q.prepare(good_headline(), DIRECTORY, now=NOW))
        rec = SC.public_record(it, "2026-12-12T00:30:00+05:30")
        self.assertEqual(SC.validate_public(rec), [])
        for k in SC.PRIVATE_ONLY + ("thumbnail", "html"):
            with self.subTest(field=k):
                bad = dict(rec, **{k: "x"})
                self.assertTrue(any(p.startswith("private_or_unknown_fields") for p in SC.validate_public(bad)))
        missing = dict(rec)
        del missing["url"]
        self.assertTrue(any(p.startswith("missing_fields") for p in SC.validate_public(missing)))

    def test_the_validator_checks_every_value(self):
        it = approved(Q.prepare(good_announcement(), DIRECTORY, now=NOW))
        rec = SC.public_record(it, "2026-12-12T00:30:00+05:30")
        bad_values = {
            "schema_version": 2, "id": "x1", "stream": "rumours", "headline": "<b>x</b>", "summary": "short", "categories": [],
            "symbol": "lt", "source_name": "", "source_type": "blog", "url": "http://x.example/a", "published_at": "11-12-2026",
            "approved_at": "2026-12-12",
        }
        for k, v in bad_values.items():
            with self.subTest(field=k):
                self.assertTrue(SC.validate_public(dict(rec, **{k: v})), k)
        self.assertTrue(SC.validate_public(dict(rec, categories=["Orders and Contracts", "Orders and Contracts"])))
        self.assertTrue(SC.validate_public(dict(rec, categories=["Gossip"])))
        self.assertTrue(SC.validate_public(dict(rec, symbol=None, company=None)))            # announcements need a symbol
        self.assertTrue(SC.validate_public(dict(rec, company=None)))                         # both or neither
        self.assertTrue(SC.validate_public(dict(rec, source_type="media")))                  # wrong stream for media

    def test_a_market_wide_headline_record(self):
        rec = SC.public_record(approved(Q.prepare(good_headline(), DIRECTORY, now=NOW)), "2026-12-12T00:30:00+05:30")
        self.assertEqual((rec["symbol"], rec["company"]), (None, None))
        self.assertEqual(SC.validate_public(rec), [])

    def test_check_item_catches_tampering(self):
        it = Q.prepare(good_announcement(), DIRECTORY, now=NOW)
        self.assertTrue(SC.check_item(dict(it, stream="business_market_headlines")))
        self.assertTrue(SC.check_item(dict(it, extra=1)))
        self.assertTrue(SC.check_item(dict(it, source_text="x" * 1001)))
        self.assertTrue(SC.check_item(dict(it, rights_review={"ticked": False})))
        self.assertTrue(SC.check_item(dict(it, market_wide=True)))


class JsonSchemaFileTests(unittest.TestCase):
    def setUp(self):
        self.schema = SC.load_json_schema()

    def test_fields_and_required_match_the_code(self):
        self.assertEqual(tuple(self.schema["properties"]), SC.PUBLIC_FIELDS)
        self.assertEqual(self.schema["required"], list(SC.PUBLIC_FIELDS))
        self.assertIs(self.schema["additionalProperties"], False)

    def test_vocabularies_match_the_code(self):
        p = self.schema["properties"]
        self.assertEqual(p["schema_version"]["const"], SCHEMA_VERSION)
        self.assertEqual(tuple(p["categories"]["items"]["enum"]), CATEGORIES)
        self.assertEqual(tuple(p["stream"]["enum"]), SC.STREAMS)
        self.assertEqual(tuple(p["source_type"]["enum"]), SC.SOURCE_TYPES)
        self.assertEqual(p["id"]["pattern"], SC.ID_RE.pattern)
        self.assertEqual(p["published_at"]["pattern"], SC.PUBLISHED_RE.pattern)
        self.assertEqual(p["approved_at"]["pattern"], SC.STAMP_RE.pattern)
        self.assertEqual(p["symbol"]["pattern"], SC.SYMBOL_RE.pattern)

    def test_limits_match_the_code(self):
        from news_admin import text as T
        p = self.schema["properties"]
        self.assertEqual(p["headline"]["maxLength"], T.MAX_HEADLINE)
        self.assertEqual((p["summary"]["minLength"], p["summary"]["maxLength"]), (T.MIN_SUMMARY, T.MAX_SUMMARY))
        self.assertEqual(p["source_name"]["maxLength"], T.MAX_SOURCE_NAME)
        self.assertEqual(p["url"]["maxLength"], T.MAX_URL)
        self.assertEqual(p["company"]["maxLength"], T.MAX_COMPANY)


class EndToEndTests(unittest.TestCase):
    """Every fixture through parsing and processing: each resulting item is well formed, and nothing is publishable while pending."""
    CASES = [
        ("nse_table_paste.txt", "paste", "exchange_announcement", 4),
        ("nse_headerless_paste.txt", "paste", "exchange_announcement", 2),
        ("bse_blocks_paste.txt", "paste", "exchange_announcement", 2),
        ("spreadsheet_pipe_paste.txt", "paste", "media_news", 2),
        ("upload_template.csv", "csv", "media_news", 5),
        ("upload_excel_cp1252.csv", "csv", "media_news", 2),
        ("upload_template.xlsx", "xlsx", "media_news", 3),
        ("upload_formulas.xlsx", "xlsx", "media_news", 2),
    ]

    def run_case(self, name, how, kind):
        path = os.path.join(FIX, name)
        if how == "paste":
            with open(path, encoding="utf-8", newline="") as f:
                res = P.parse_paste(f.read(), kind)
        else:
            with open(path, "rb") as f:
                res = (P.parse_csv if how == "csv" else P.parse_xlsx)(f.read(), kind)
        return res, Q.prepare_all(res.drafts, DIRECTORY, now=NOW)

    def test_every_fixture(self):
        kinds_seen = set()
        for name, how, kind, n in self.CASES:
            with self.subTest(fixture=name):
                res, items = self.run_case(name, how, kind)
                self.assertEqual(len(items), n)
                for it in items:
                    self.assertEqual(SC.check_item(it), [], it["origin"])
                    self.assertEqual(it["state"], "pending")
                    self.assertTrue(SC.publish_problems(it))
                    kinds_seen.add(it["kind"])
        self.assertEqual(kinds_seen, set(SC.KINDS))           # fixtures cover all four input kinds

    def test_clean_template_rows_become_approvable_after_the_rights_tick(self):
        _, items = self.run_case("upload_template.csv", "csv", "media_news")
        ok = [it for it in items if Q.can_approve(it, review_ticked=True)[0]]
        self.assertEqual([it["kind"] for it in ok], ["exchange_announcement", "company_press_release", "official_press_release", "media_news"])
        for it in ok:
            self.assertEqual(SC.publish_problems(approved(it), "2026-12-12T00:30:00+05:30"), [], it["origin"])

    def test_bse_paste_needs_a_symbol_pick_and_a_link(self):
        _, items = self.run_case("bse_blocks_paste.txt", "paste", "exchange_announcement")
        titan, hal = items
        self.assertEqual(titan["symbol_status"], "candidates")
        self.assertEqual(titan["symbol_candidates"][0]["symbol"], "TITAN")
        self.assertTrue(titan["routine"])
        self.assertEqual(hal["categories"], ["Orders and Contracts"])
        self.assertEqual(hal["rights"]["status"], R.BLOCKED)


if __name__ == "__main__":
    unittest.main()
