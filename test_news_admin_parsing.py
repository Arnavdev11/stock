"""
Offline tests: news_admin parsing - the Add-news form, the paste box (NSE table rows, BSE announcement blocks, spreadsheet rows),
CSV and XLSX uploads, and publication dates.

All fixtures under tests/fixtures/news_admin/ are synthetic examples written for these tests (invented wording and example links);
only stock_directory_sample.json holds real directory rows (symbol, ISIN, name).
"""
import datetime as dt
import io
import os
import unittest
import zipfile

from news_admin import parsing as P
from news_admin import xlsx as X

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "fixtures", "news_admin")


def fixture(name, mode="r"):
    with open(os.path.join(FIX, name), mode, **({} if "b" in mode else {"encoding": "utf-8", "newline": ""})) as f:
        return f.read()


def problems(res):
    return " | ".join(p["problem"] for p in res.problems)


class FormTests(unittest.TestCase):
    def test_a_complete_form_gives_one_draft(self):
        res = P.parse_form({"kind": "", "date": "11-12-2026", "time": "17:05", "symbol": "lt", "headline": "L&T wins an order",
                            "summary": "Larsen & Toubro said it received an order.", "source_name": "NSE",
                            "source_url": "https://nsearchives.nseindia.com/corporate/LT.pdf", "categories": "Orders"}, "exchange_announcement")
        self.assertEqual(res.problems, [])
        self.assertEqual(len(res.drafts), 1)
        d = res.drafts[0]
        self.assertEqual(d["kind"], "exchange_announcement")
        self.assertEqual(d["symbol"], "lt")                     # upper-casing happens at verification, not here
        self.assertEqual(d["published_at"], "2026-12-11T17:05:00+05:30")
        self.assertEqual(d["origin"], {"input": "form", "row": 1})
        self.assertEqual(set(d), set(P.DRAFT_KEYS))

    def test_an_empty_form_is_refused(self):
        res = P.parse_form({}, "media_news")
        self.assertEqual(res.drafts, [])
        self.assertIn("empty", problems(res))

    def test_unknown_form_fields_are_reported_and_ignored(self):
        res = P.parse_form({"headline": "x", "password": "secret"}, "media_news")
        self.assertEqual(res.unknown_columns, ["password"])
        self.assertNotIn("secret", repr(res.drafts))

    def test_source_text_over_1000_characters_is_refused(self):
        res = P.parse_form({"headline": "x", "source_text": "word " * 250}, "media_news")
        self.assertEqual(res.drafts, [])
        self.assertIn("too_long", problems(res))

    def test_exactly_1000_characters_of_source_text_is_accepted(self):
        res = P.parse_form({"headline": "x", "source_text": "a" * 1000}, "media_news")
        self.assertEqual(len(res.drafts), 1)

    def test_an_unknown_kind_is_refused(self):
        res = P.parse_form({"kind": "rumour", "headline": "x"}, "media_news")
        self.assertEqual(res.drafts, [])
        self.assertIn("kind_not_recognised", problems(res))

    def test_kind_aliases(self):
        for alias, kind in (("NSE", "exchange_announcement"), ("bse", "exchange_announcement"), ("Company press release", "company_press_release"),
                            ("PIB", "official_press_release"), ("sebi", "official_press_release"), ("Financial news", "media_news"),
                            ("media", "media_news")):
            with self.subTest(alias=alias):
                self.assertEqual(P.parse_form({"kind": alias, "headline": "x"}, "media_news").drafts[0]["kind"], kind)

    def test_default_kind_must_be_known(self):
        with self.assertRaises(ValueError):
            P.parse_form({"headline": "x"}, "tweet")

    def test_a_link_cell_that_is_not_a_web_address_is_dropped_with_a_warning(self):
        d = P.parse_form({"headline": "x", "source_url": "PDF (212 KB)"}, "media_news").drafts[0]
        self.assertEqual(d["source_url"], "")
        self.assertTrue(any("not a web address" in w for w in d["warnings"]))

    def test_source_name_is_inferred_only_from_exchange_and_pib_links(self):
        for url, name in (("https://www.bseindia.com/x.pdf", "BSE"), ("https://nsearchives.nseindia.com/x.pdf", "NSE"),
                          ("https://pib.gov.in/PressReleasePage.aspx?PRID=1", "PIB"), ("https://www.livemint.com/x", "")):
            with self.subTest(url=url):
                self.assertEqual(P.parse_form({"headline": "x", "source_url": url}, "media_news").drafts[0]["source_name"], name)

    def test_summary_keeps_its_line_break_but_headline_is_one_line(self):
        d = P.parse_form({"headline": "two\nlines", "summary": "line one\r\nline two"}, "media_news").drafts[0]
        self.assertEqual(d["headline"], "two lines")
        self.assertEqual(d["summary"], "line one\nline two")


class NseTablePasteTests(unittest.TestCase):
    def setUp(self):
        self.res = P.parse_paste(fixture("nse_table_paste.txt"), "exchange_announcement")
        self.by_sym = {d["symbol"]: d for d in self.res.drafts}

    def test_rows_are_read_with_the_exchange_subject_kept_as_the_source_headline(self):
        self.assertEqual(sorted(self.by_sym), ["BEL", "LT", "TITAN", "XYZNOTREAL"])
        lt = self.by_sym["LT"]
        self.assertEqual(lt["source_headline"], "Award of Order / Receipt of Order")
        self.assertEqual(lt["headline"], "")
        self.assertEqual(lt["company"], "Larsen & Toubro Limited")
        self.assertEqual(lt["source_url"], "https://nsearchives.nseindia.com/corporate/LT_11122026170531_Order.pdf")
        self.assertEqual(lt["published_at"], "2026-12-11T17:05:40+05:30")   # broadcast time, not receipt time
        self.assertEqual(lt["source_name"], "NSE")

    def test_a_details_cell_broken_over_three_lines_is_joined(self):
        bel = self.by_sym["BEL"]
        self.assertIn("received orders worth Rs 512 crore since the last disclosure", bel["source_text"])
        self.assertEqual(bel["published_at"], "2026-12-10T19:44:02+05:30")

    def test_an_attachment_label_is_not_taken_as_a_link(self):
        self.assertEqual(self.by_sym["BEL"]["source_url"], "")

    def test_the_repeated_header_row_is_skipped(self):
        self.assertNotIn("SYMBOL", self.by_sym)

    def test_an_item_over_1000_characters_is_refused_and_the_rest_kept(self):
        self.assertNotIn("TCS", self.by_sym)
        self.assertEqual(len(self.res.problems), 1)
        self.assertIn("too_long", self.res.problems[0]["problem"])
        self.assertEqual(self.res.problems[0]["row"], 12)          # line number in the paste

    def test_unknown_symbols_are_kept_for_the_verification_step(self):
        self.assertIn("XYZNOTREAL", self.by_sym)

    def test_line_numbers_point_at_the_paste(self):
        self.assertEqual(self.by_sym["TITAN"]["origin"], {"input": "paste", "row": 3})
        self.assertEqual(self.by_sym["BEL"]["origin"]["row"], 6)


class OtherPasteTests(unittest.TestCase):
    def test_headerless_rows_follow_the_plan_order(self):
        res = P.parse_paste(fixture("nse_headerless_paste.txt"), "exchange_announcement")
        self.assertEqual([d["symbol"] for d in res.drafts], ["RELIANCE", "itc"])
        self.assertTrue(any("no header row" in w for w in res.warnings))
        self.assertEqual(res.drafts[0]["published_at"], "2026-12-11T16:30:00+05:30")
        self.assertEqual(res.drafts[1]["published_at"], "2026-12-10T14:05:00+05:30")
        self.assertEqual(res.drafts[1]["source_headline"], "Outcome of Board Meeting - Dividend")

    def test_bse_announcement_blocks(self):
        res = P.parse_paste(fixture("bse_blocks_paste.txt"), "exchange_announcement")
        self.assertEqual(res.problems, [])
        self.assertEqual(len(res.drafts), 2)
        titan, hal = res.drafts
        self.assertEqual(titan["company"], "Titan Company Ltd")
        self.assertEqual(titan["source_name"], "BSE")
        self.assertEqual(titan["source_url"], "https://www.bseindia.com/xml-data/corpfiling/AttachLive/example-titan.pdf")
        self.assertEqual(titan["published_at"], "2026-12-11T18:20:15+05:30")   # disseminated time
        self.assertNotIn("Exchange Received Time", titan["source_text"])
        self.assertTrue(any("500114 is not an NSE symbol" in w for w in titan["warnings"]))
        self.assertEqual(hal["source_url"], "")
        self.assertTrue(any("no link" in w for w in hal["warnings"]))

    def test_a_bse_block_over_1000_characters_is_refused(self):
        text = "Titan Company Ltd - 500114 - Updates\n" + ("x" * 1001) + "\nExchange Disseminated Time 11-12-2026 18:20:15\n"
        res = P.parse_paste(text, "exchange_announcement")
        self.assertEqual(res.drafts, [])
        self.assertIn("too_long", problems(res))

    def test_markdown_style_pipe_rows(self):
        res = P.parse_paste(fixture("spreadsheet_pipe_paste.txt"), "media_news")
        self.assertEqual(len(res.drafts), 2)
        self.assertEqual(res.drafts[0]["kind"], "media_news")
        self.assertEqual(res.drafts[0]["symbol"], "market-wide")
        self.assertEqual(res.drafts[0]["published_at"], "2026-12-11T21:15:00+05:30")
        self.assertEqual(res.drafts[1]["kind"], "official_press_release")

    def test_wide_space_separated_rows(self):
        text = "symbol    headline                 date          source_url\nTCS    TCS wins a deal    11-12-2026    https://www.tcs.com/news/x\n"
        res = P.parse_paste(text, "company_press_release")
        self.assertEqual(len(res.drafts), 1)
        self.assertEqual(res.drafts[0]["symbol"], "TCS")
        self.assertEqual(res.drafts[0]["headline"], "TCS wins a deal")

    def test_empty_paste(self):
        self.assertIn("empty", problems(P.parse_paste("  \n\t\n", "media_news")))

    def test_too_many_rows(self):
        text = "\n".join("TCS\tTCS\tUpdates\t11-12-2026\thttps://x.example/%d" % i for i in range(P.MAX_PASTE_ROWS + 5))
        res = P.parse_paste(text, "exchange_announcement")
        self.assertEqual(res.drafts, [])
        self.assertIn("too_many_rows", problems(res))

    def test_too_many_characters(self):
        self.assertIn("too_long", problems(P.parse_paste("x" * (P.MAX_PASTE_CHARS + 1), "media_news")))

    def test_crlf_and_non_breaking_spaces(self):
        res = P.parse_paste("SYMBOL\tSUBJECT\tDATE\r\nTCS \tUpdates\t11-12-2026\r\n", "exchange_announcement")
        self.assertEqual(res.drafts[0]["symbol"], "TCS")


class CsvTests(unittest.TestCase):
    def test_the_template_with_all_four_kinds(self):
        res = P.parse_csv(fixture("upload_template.csv", "rb"), "media_news")
        self.assertEqual(res.problems, [])
        kinds = [d["kind"] for d in res.drafts]
        self.assertEqual(kinds, ["exchange_announcement", "company_press_release", "official_press_release", "media_news", "media_news"])
        self.assertEqual([d["origin"]["row"] for d in res.drafts], [2, 3, 4, 5, 6])
        self.assertEqual(res.drafts[2]["published_at"], "2026-12-09")       # no time: date only, never an invented time
        self.assertEqual(res.drafts[3]["published_at"], "2026-12-11T20:30:00+05:30")
        self.assertEqual(res.drafts[2]["note"], "check MPC minutes date")

    def test_excel_windows_1252_semicolon_file(self):
        res = P.parse_csv(fixture("upload_excel_cp1252.csv", "rb"), "media_news")
        self.assertEqual(res.problems, [])
        self.assertEqual(res.unknown_columns, ["extra column"])
        self.assertIn("–", res.drafts[0]["headline"])                 # the en dash survived decoding
        formula = res.drafts[1]
        self.assertTrue(formula["headline"].startswith("=HYPERLINK"))        # kept as text
        self.assertTrue(any("never evaluated" in w for w in formula["warnings"]))
        self.assertTrue(formula["summary"].startswith("-Markets"))

    def test_a_header_is_required(self):
        res = P.parse_csv(b"TCS,Updates,11-12-2026\n", "media_news")
        self.assertIn("header_missing", problems(res))

    def test_size_and_row_limits(self):
        self.assertIn("too_large", problems(P.parse_csv(b"x" * (P.MAX_UPLOAD_BYTES + 1), "media_news")))
        body = "headline,date\n" + "".join("h%d,11-12-2026\n" % i for i in range(P.MAX_UPLOAD_ROWS + 1))
        self.assertIn("too_many_rows", problems(P.parse_csv(body.encode(), "media_news")))
        body = "headline,date\n" + "".join("h%d,11-12-2026\n" % i for i in range(P.MAX_UPLOAD_ROWS))
        self.assertEqual(len(P.parse_csv(body.encode(), "media_news").drafts), P.MAX_UPLOAD_ROWS)

    def test_binary_data_is_refused(self):
        self.assertIn("not_text", problems(P.parse_csv(b"headline,date\n\x00\x01", "media_news")))

    def test_a_cell_over_1000_characters_refuses_that_row_only(self):
        body = "headline,summary,date\nok,fine,11-12-2026\nlong,%s,11-12-2026\n" % ("y" * 1001)
        res = P.parse_csv(body.encode(), "media_news")
        self.assertEqual([d["headline"] for d in res.drafts], ["ok"])
        self.assertEqual(res.problems[0]["row"], 3)

    def test_an_unreadable_date_is_a_warning_on_the_draft(self):
        res = P.parse_csv(b"headline,date\nx,31-02-2026\n", "media_news")
        self.assertIsNone(res.drafts[0]["published_at"])
        self.assertTrue(any("date_not_readable" in w for w in res.drafts[0]["warnings"]))


class XlsxTests(unittest.TestCase):
    def test_the_template_workbook(self):
        res = P.parse_xlsx(fixture("upload_template.xlsx", "rb"), "media_news")
        self.assertEqual(res.problems, [])
        self.assertEqual([d["kind"] for d in res.drafts], ["exchange_announcement", "official_press_release", "media_news"])
        self.assertEqual([d["origin"]["row"] for d in res.drafts], [2, 3, 5])            # the blank row 4 is skipped, numbering kept
        self.assertEqual(res.drafts[0]["published_at"], "2026-12-11T16:30:00+05:30")     # date cell + time cell
        self.assertEqual(res.drafts[1]["published_at"], "2026-12-10T15:30:00+05:30")     # one date-time cell

    def test_formulas_are_read_as_text_and_never_evaluated(self):
        res = P.parse_xlsx(fixture("upload_formulas.xlsx", "rb"), "media_news")
        d = res.drafts[0]
        self.assertEqual(d["headline"], '=CONCAT("Sensex ","jumps")')
        self.assertEqual(d["summary"], "=1+1")                                           # not 2
        self.assertIsNone(d["published_at"])                                               # =TODAY() is not a date
        self.assertEqual(d["source_url"], "")                                              # =HYPERLINK(...) is not a link
        self.assertGreaterEqual(sum("never evaluated" in w for w in d["warnings"]), 4)

    def test_a_number_in_a_general_format_date_cell_is_not_guessed(self):
        d = P.parse_xlsx(fixture("upload_formulas.xlsx", "rb"), "media_news").drafts[1]
        self.assertIsNone(d["published_at"])

    def test_size_limit_and_not_a_zip(self):
        self.assertIn("too_large", problems(P.parse_xlsx(b"x" * (P.MAX_UPLOAD_BYTES + 1), "media_news")))
        self.assertIn("xlsx_not_readable", problems(P.parse_xlsx(b"not a zip", "media_news")))


def build_xlsx(sheet_rows_xml, shared=None, styles=None, extra=None, sheet_xml=None, doctype=False):
    """A minimal .xlsx written by hand (no openpyxl), for reader edge cases."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="S" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        if shared is not None:
            z.writestr("xl/sharedStrings.xml", '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">%s</sst>'
                       % "".join("<si><t>%s</t></si>" % s for s in shared))
        if styles is not None:
            z.writestr("xl/styles.xml", styles)
        dtd = '<!DOCTYPE x [<!ENTITY a "aaaa">]>' if doctype else ""
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml or ('<?xml version="1.0"?>%s<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                                                             '<sheetData>%s</sheetData></worksheet>' % (dtd, sheet_rows_xml)))
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


class XlsxReaderTests(unittest.TestCase):
    STYLES = ('<?xml version="1.0"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<numFmts count="1"><numFmt numFmtId="164" formatCode="dd\\-mmm\\-yyyy hh:mm"/></numFmts>'
              '<cellXfs count="4"><xf numFmtId="0"/><xf numFmtId="14"/><xf numFmtId="20"/><xf numFmtId="164"/></cellXfs></styleSheet>')

    def test_shared_inline_numbers_dates_times_and_gaps(self):
        rows = ('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="inlineStr"><is><t>inline</t></is></c></row>'
                '<row r="2"><c r="A2" s="1"><v>46367</v></c><c r="B2" s="2"><v>0.75</v></c><c r="C2" s="3"><v>46367.5</v></c><c r="D2"><v>42</v></c></row>')
        got, trunc = X.read_rows(build_xlsx(rows, shared=["hello"], styles=self.STYLES))
        self.assertFalse(trunc)
        self.assertEqual(got[0][0].value, "hello")
        self.assertIsNone(got[0][1])
        self.assertEqual(got[0][2].value, "inline")
        self.assertEqual(got[1][0].value, dt.date(2026, 12, 11))
        self.assertEqual(got[1][1].value, dt.time(18, 0))
        self.assertEqual(got[1][2].value, dt.datetime(2026, 12, 11, 12, 0))
        self.assertEqual(got[1][3].value, 42)

    def test_formula_cells_ignore_their_cached_value(self):
        rows = '<row r="1"><c r="A1"><f>SUM(1,2)</f><v>3</v></c><c r="B1" t="str"><f>A1&amp;"x"</f><v>3x</v></c></row>'
        got, _ = X.read_rows(build_xlsx(rows))
        self.assertEqual((got[0][0].value, got[0][0].formula), ("=SUM(1,2)", True))
        self.assertEqual(got[0][1].value, '=A1&"x"')

    def test_doctype_and_entities_are_refused(self):
        with self.assertRaises(X.XlsxError):
            X.read_rows(build_xlsx('<row r="1"><c r="A1" t="inlineStr"><is><t>&a;</t></is></c></row>', doctype=True))

    def test_an_archive_that_expands_too_far_is_refused(self):
        data = build_xlsx("", extra={"xl/media/big.bin": b"\0" * (X.MAX_UNCOMPRESSED + 1)})
        with self.assertRaises(X.XlsxError):
            X.read_rows(data)

    def test_a_worksheet_path_outside_the_workbook_is_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("xl/workbook.xml", '<workbook xmlns:r="r"><sheets><sheet r:id="rId1"/></sheets></workbook>')
            z.writestr("xl/_rels/workbook.xml.rels", '<Relationships><Relationship Id="rId1" Target="../../etc/passwd"/></Relationships>')
        with self.assertRaises(X.XlsxError):
            X.read_rows(buf.getvalue())

    def test_row_limit_reports_truncation(self):
        rows = "".join('<row r="%d"><c r="A%d"><v>%d</v></c></row>' % (i, i, i) for i in range(1, 8))
        got, trunc = X.read_rows(build_xlsx(rows), max_rows=5)
        self.assertTrue(trunc)
        self.assertEqual(len(got), 5)

    def test_xlsx_upload_over_500_rows_is_refused(self):
        rows = '<row r="1"><c r="A1" t="inlineStr"><is><t>headline</t></is></c><c r="B1" t="inlineStr"><is><t>date</t></is></c></row>'
        rows += "".join('<row r="%d"><c r="A%d" t="inlineStr"><is><t>h</t></is></c></row>' % (i, i) for i in range(2, P.MAX_UPLOAD_ROWS + 3))
        self.assertIn("too_many_rows", problems(P.parse_xlsx(build_xlsx(rows), "media_news")))

    def test_the_1904_date_system(self):
        data = build_xlsx('<row r="1"><c r="A1" s="1"><v>0</v></c></row>', styles=self.STYLES)
        buf = io.BytesIO(data)
        out = io.BytesIO()
        with zipfile.ZipFile(buf) as zin, zipfile.ZipFile(out, "w") as zout:
            for i in zin.infolist():
                b = zin.read(i.filename)
                if i.filename == "xl/workbook.xml":
                    b = b.replace(b"<sheets>", b'<workbookPr date1904="1"/><sheets>')
                zout.writestr(i, b)
        got, _ = X.read_rows(out.getvalue())
        self.assertEqual(got[0][0].value, dt.date(1904, 1, 1))

    def test_format_code_detection(self):
        for code, kind in (("dd/mm/yyyy", "date"), ("hh:mm", "time"), ("d-mmm-yy h:mm", "datetime"), ("0.00", None), ('"Day "0', None),
                           ("[$-409]mmmm d, yyyy", "date"), ("#,##0", None), ("mm:ss", "time")):
            with self.subTest(code=code):
                self.assertEqual(X._format_kind(code), kind)


class DateTests(unittest.TestCase):
    def test_accepted_formats_are_day_first_ist(self):
        cases = [
            (("11-Dec-2026 18:20:15",), "2026-12-11T18:20:15+05:30"),
            (("11-12-2026", "17:05"), "2026-12-11T17:05:00+05:30"),
            (("03/04/2026",), "2026-04-03"),                                  # 3 April, not 4 March
            (("2026-12-09",), "2026-12-09"),
            (("11 Dec 2026", "8:30 PM"), "2026-12-11T20:30:00+05:30"),
            (("December 11, 2026",), "2026-12-11"),
            (("11.12.2026", "09.15"), "2026-12-11T09:15:00+05:30"),
            (("11-12-2026", "18:45 IST"), "2026-12-11T18:45:00+05:30"),
            ((None, None, "2026-12-11T12:00:00Z"), "2026-12-11T17:30:00+05:30"),   # UTC converted to IST
            ((dt.date(2026, 12, 11), dt.time(9, 5)), "2026-12-11T09:05:00+05:30"),
        ]
        for args, want in cases:
            with self.subTest(args=args):
                got, _, prob = P.parse_when(*args)
                self.assertIsNone(prob)
                self.assertEqual(got, want)

    def test_problems(self):
        for args, word in ((("",), "date_missing"), (("31-02-2026",), "date_not_readable"), (("11-12-2026", "25:99"), "time_not_readable"),
                           (("11-12-1999",), "date_out_of_range"), (("yesterday",), "date_not_readable")):
            with self.subTest(args=args):
                got, _, prob = P.parse_when(*args)
                self.assertIsNone(got)
                self.assertIn(word, prob)

    def test_date_only_never_invents_a_time(self):
        got, known, _ = P.parse_when("11-12-2026")
        self.assertEqual((got, known), ("2026-12-11", False))


if __name__ == "__main__":
    unittest.main()
