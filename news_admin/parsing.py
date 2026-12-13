"""
news_admin/parsing.py - every input path -> drafts.

  parse_form(fields, default_kind)      one item from the Add-news form
  parse_paste(text, default_kind)       the paste box: rows copied from the NSE announcements table, BSE announcement blocks,
                                        or any spreadsheet (tab-, pipe- or wide-space-separated, with or without a header row)
  parse_csv(data, default_kind)         .csv upload against the template (UTF-8, UTF-8 with BOM, or Windows-1252 as Excel saves it)
  parse_xlsx(data, default_kind)        .xlsx upload against the template (first sheet; formulas read as text, never evaluated)

A draft is a plain dict with the DRAFT_KEYS below, all strings except `origin` and `warnings`. Drafts are not checked here beyond
what the input itself can tell (limits, formula characters, unreadable dates); process.prepare() does the rest.

Limits (approved plan): pasted source text over 1,000 characters per item is refused; uploads at most 2 MB and 500 rows.
"""
import csv
import datetime as dt
import io
import re

from . import text as T
from .schema import KINDS
from .xlsx import read_rows, XlsxError

MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_UPLOAD_ROWS = 500
MAX_PASTE_ROWS = 200
MAX_PASTE_CHARS = 200_000
MAX_ROW_CHARS = T.MAX_SOURCE_TEXT          # one pasted item (all its cells together) may not exceed this

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
TEMPLATE_COLUMNS = ("kind", "date", "time", "symbol", "company", "headline", "summary", "source_name", "source_url", "categories", "note")
OPTIONAL_COLUMNS = ("isin", "source_headline", "source_text")
DRAFT_KEYS = ("kind", "date", "time", "symbol", "isin", "company", "headline", "source_headline", "summary", "source_name", "source_url",
              "source_text", "categories", "note", "published_at", "origin", "warnings")

# Header aliases -> draft key. Exchange table headers map the published subject to source_headline (the exchange's own wording),
# and the details column to source_text.
HEADER_ALIASES = {
    "kind": "kind", "type": "kind", "input kind": "kind", "item kind": "kind",
    "date": "date", "publication date": "date", "published date": "date", "news date": "date",
    "time": "time", "publication time": "time", "published time": "time",
    "broadcast date/time": "datetime", "broadcast date time": "datetime", "broadcast date": "datetime", "date/time": "datetime",
    "date time": "datetime", "datetime": "datetime", "published": "datetime", "published at": "datetime", "dissemination": "_ignore",
    "exchange disseminated time": "datetime",
    "symbol": "symbol", "nse symbol": "symbol", "ticker": "symbol", "nse code": "symbol",
    "isin": "isin", "isin code": "isin",
    "company": "company", "company name": "company", "security name": "company", "name of the company": "company", "issuer": "company",
    "headline": "headline", "your headline": "headline", "own headline": "headline",
    "subject": "source_headline", "title": "source_headline", "source headline": "source_headline", "source_headline": "source_headline",
    "publisher headline": "source_headline", "original headline": "source_headline", "announcement": "source_headline", "purpose": "source_headline",
    "details": "source_text", "description": "source_text", "source text": "source_text", "source_text": "source_text", "text": "source_text",
    "summary": "summary", "your summary": "summary",
    "source_name": "source_name", "source name": "source_name", "source": "source_name", "attribution": "source_name", "publisher": "source_name",
    "source_url": "source_url", "source url": "source_url", "link": "source_url", "url": "source_url", "attachment": "source_url",
    "attachment link": "source_url", "original link": "source_url", "pdf": "source_url", "source link": "source_url",
    "categories": "categories", "category": "categories",
    "note": "note", "notes": "note", "private note": "note",
    # read and ignored, with a warning (they are not NSE symbols / not needed)
    "security code": "_bse_code", "scrip code": "_bse_code", "bse code": "_bse_code",
    "receipt": "_ignore", "difference": "_ignore", "exchange received time": "_ignore", "time taken": "_ignore", "sr no": "_ignore",
    "sr. no.": "_ignore", "s no": "_ignore", "#": "_ignore",
}
KIND_ALIASES = {
    "exchange_announcement": "exchange_announcement", "announcement": "exchange_announcement", "nse": "exchange_announcement",
    "bse": "exchange_announcement", "exchange": "exchange_announcement", "nse/bse announcement": "exchange_announcement",
    "exchange announcement": "exchange_announcement", "filing": "exchange_announcement",
    "company_press_release": "company_press_release", "company press release": "company_press_release", "company release": "company_press_release",
    "company": "company_press_release", "press release (company)": "company_press_release",
    "official_press_release": "official_press_release", "official press release": "official_press_release", "official": "official_press_release",
    "government": "official_press_release", "regulator": "official_press_release", "pib": "official_press_release", "sebi": "official_press_release",
    "rbi": "official_press_release",
    "media_news": "media_news", "media": "media_news", "news": "media_news", "headline": "media_news", "business headline": "media_news",
    "financial news": "media_news", "media news": "media_news",
}
# NSE table order when a paste has no header row (approved plan: symbol, company, subject, date, link)
HEADERLESS_ORDER = ("symbol", "company", "source_headline", "datetime", "source_url")

_DT_FORMATS = (  # day-first throughout
    "%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M",
               "%d/%m/%Y %I:%M %p", "%d-%b-%Y %I:%M %p", "%d %b %Y %H:%M", "%d %b %Y %I:%M %p", "%d %B %Y %H:%M", "%d %B %Y %I:%M %p",
               "%b %d, %Y %I:%M %p", "%B %d, %Y %I:%M %p", "%b %d, %Y %H:%M", "%B %d, %Y %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
               "%d.%m.%Y %H:%M")
_D_FORMATS = ("%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%d.%m.%Y", "%d-%B-%Y",
              "%d %b, %Y", "%d %B, %Y", "%Y/%m/%d")
_T_FORMATS = ("%H:%M:%S", "%H:%M", "%I:%M %p", "%I:%M:%S %p", "%I:%M%p", "%I %p", "%I%p", "%H.%M")
_TZ_WORDS = re.compile(r"\s*\b(IST|hrs|hours|hrs\.)\b\.?\s*", re.I)


class ParseResult:
    def __init__(self):
        self.drafts, self.problems, self.warnings, self.unknown_columns = [], [], [], []

    def as_dict(self):
        return {"drafts": self.drafts, "problems": self.problems, "warnings": self.warnings, "unknown_columns": self.unknown_columns}

    def refuse(self, row, msg):
        self.problems.append({"row": row, "problem": msg})


def _new_draft(origin, row):
    d = {k: "" for k in DRAFT_KEYS}
    d["published_at"] = None
    d["origin"] = {"input": origin, "row": row}
    d["warnings"] = []
    return d


def norm_header(h):
    s = T.one_line(h).lower().strip().strip(":").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def map_header(cells):
    """-> (list of draft keys or None per column, unknown header labels)."""
    keys, unknown = [], []
    for c in cells:
        h = norm_header(c)
        k = HEADER_ALIASES.get(h) or HEADER_ALIASES.get(h.replace("_", " "))
        if k is None and h:
            unknown.append(T.one_line(c))
        keys.append(k)
    return keys, unknown


def kind_of(value, default_kind):
    v = norm_header(value)
    if not v:
        return default_kind, None
    k = KIND_ALIASES.get(v) or KIND_ALIASES.get(v.replace("-", " "))
    if k is None:
        return None, "kind_not_recognised: %r (use exchange_announcement, company_press_release, official_press_release or media_news)" % T.one_line(value)
    return k, None


# --------------------------------------------------------------------------------------------------------------------------- dates

def _strip_tz(s):
    return _TZ_WORDS.sub(" ", s).strip()


def parse_when(date_value, time_value=None, datetime_value=None):
    """Owner-given publication date/time (IST) -> (published_at or None, time_known, problem or None).
    Dates are read day-first (Indian convention: 03/04/2026 is 3 April). An explicit UTC offset is converted to IST."""
    def as_dt(v):
        if isinstance(v, dt.datetime):
            return v if v.tzinfo is None else v.astimezone(IST).replace(tzinfo=None), True
        if isinstance(v, dt.date):
            return dt.datetime(v.year, v.month, v.day), False
        s = _strip_tz(T.one_line(v))
        if not s:
            return None, False
        try:
            iso = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
            if iso.tzinfo is not None:
                return iso.astimezone(IST).replace(tzinfo=None), True
            return iso, ("T" in s or " " in s)
        except ValueError:
            pass
        for f in _DT_FORMATS:
            try:
                return dt.datetime.strptime(s, f), True
            except ValueError:
                pass
        for f in _D_FORMATS:
            try:
                return dt.datetime.strptime(s, f), False
            except ValueError:
                pass
        raise ValueError(s)

    def as_time(v):
        if isinstance(v, dt.time):
            return v
        if isinstance(v, dt.datetime):
            return v.time()
        s = _strip_tz(T.one_line(v)).upper()
        if re.fullmatch(r"\d{1,2}\.\d{2}", s):
            s = s.replace(".", ":")
        if not s:
            return None
        for f in _T_FORMATS:
            try:
                return dt.datetime.strptime(s, f).time()
            except ValueError:
                pass
        raise ValueError(s)

    try:
        base, has_time = as_dt(datetime_value) if datetime_value not in (None, "") else (None, False)
        if base is None:
            base, has_time = as_dt(date_value)
    except ValueError as e:
        return None, False, "date_not_readable: %r (use DD-MM-YYYY, DD-Mon-YYYY or YYYY-MM-DD)" % str(e)
    if base is None:
        return None, False, "date_missing: add the publication date"
    try:
        t = as_time(time_value) if time_value not in (None, "") else None
    except ValueError as e:
        return None, False, "time_not_readable: %r (use HH:MM, 24-hour, IST)" % str(e)
    if t is not None:
        base, has_time = dt.datetime.combine(base.date(), t), True
    if not (2000 <= base.year <= 2100):
        return None, False, "date_out_of_range: %s" % base.date().isoformat()
    if has_time:
        return base.replace(microsecond=0).isoformat() + "+05:30", True, None
    return base.date().isoformat(), False, None


# --------------------------------------------------------------------------------------------------------------------------- rows -> drafts

def _cell_text(v, warnings, col):
    """A cell value -> text. Formula-looking text is kept as plain text, with a warning."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v
    s = T.clean(v)
    if T.starts_like_formula(s):
        warnings.append("%s starts with %r: kept as plain text, never evaluated" % (col, s[0]))
    return s


def _row_to_draft(keys, cells, origin, rownum, default_kind, result, formula_cols=()):
    d = _new_draft(origin, rownum)
    raw = {}
    total = 0
    for i, key in enumerate(keys):
        if key is None or i >= len(cells):
            continue
        v = cells[i]
        if key == "_ignore":
            continue
        if i in formula_cols:
            d["warnings"].append("%s was a formula in the file: kept as its text, never evaluated" % key)
            val = T.clean(v)
        else:
            val = _cell_text(v, d["warnings"], key)
        if isinstance(val, str):
            if len(val) > MAX_ROW_CHARS:
                result.refuse(rownum, "too_long: %s has %d characters; paste the link and your summary, not the filing or article (limit %d)"
                              % (key, len(val), MAX_ROW_CHARS))
                return None
            total += len(val)
        if key in raw and raw[key] not in ("", None) and val not in ("", None):
            d["warnings"].append("two columns map to %s; the first is used" % key)
            continue
        raw[key] = val
    if origin == "paste" and total > MAX_ROW_CHARS:
        result.refuse(rownum, "too_long: this pasted item holds %d characters; paste the link and your summary, not the filing or article (limit %d)"
                      % (total, MAX_ROW_CHARS))
        return None
    if not any(v not in ("", None) for v in raw.values()):
        return "empty"
    if raw.get("_bse_code"):
        d["warnings"].append("BSE scrip code %s is not an NSE symbol: pick the NSE symbol from the candidates" % T.one_line(raw["_bse_code"]))
    for k in ("symbol", "isin", "company", "headline", "source_headline", "summary", "source_name", "source_url", "source_text", "categories", "note"):
        v = raw.get(k, "")
        if not isinstance(v, str):
            v = T.one_line(v.isoformat() if hasattr(v, "isoformat") else v)
        d[k] = v if k in ("summary", "source_text", "note") else T.one_line(v)
    if d["source_text"] and len(d["source_text"]) > T.MAX_SOURCE_TEXT:
        result.refuse(rownum, "too_long: source text over %d characters" % T.MAX_SOURCE_TEXT)
        return None
    kind, kp = kind_of(raw.get("kind", ""), default_kind)
    if kp:
        result.refuse(rownum, kp)
        return None
    d["kind"] = kind
    if d["source_url"] and not re.match(r"(?i)^https?://", d["source_url"]):
        d["warnings"].append("link cell %r is not a web address (an attachment label?): add the original https link" % d["source_url"][:60])
        d["source_url"] = ""
    published, time_known, prob = parse_when(raw.get("date"), raw.get("time"), raw.get("datetime"))
    d["date"] = T.one_line(raw.get("date")) if isinstance(raw.get("date"), str) else (raw.get("date").isoformat() if raw.get("date") else "")
    d["time"] = T.one_line(raw.get("time")) if isinstance(raw.get("time"), str) else (raw.get("time").isoformat() if raw.get("time") else "")
    d["published_at"] = published
    if prob:
        d["warnings"].append(prob)
    elif not time_known:
        d["warnings"].append("time_not_given: only the date will be shown")
    _infer_source_name(d)
    return d


def _infer_source_name(d):
    if d["source_name"]:
        return
    u = d["source_url"].lower()
    if "bseindia.com" in u:
        d["source_name"] = "BSE"
        d["warnings"].append("source name set to BSE from the link")
    elif "nseindia." in u:
        d["source_name"] = "NSE"
        d["warnings"].append("source name set to NSE from the link")
    elif "pib.gov.in" in u:
        d["source_name"] = "PIB"
        d["warnings"].append("source name set to PIB from the link")


def _rows_to_result(rows, origin, default_kind, result, header_required, formula_map=None, first_rownum=1):
    # (an NSE announcements-table header - SYMBOL / SUBJECT / BROADCAST DATE/TIME - marks the rows as NSE's, for attribution)
    """rows: list of lists of cell values. Finds the header (first row with 2+ known headers), maps and converts every later row."""
    formula_map = formula_map or {}
    keys = None
    start = 0
    for i, r in enumerate(rows[:5]):
        cand, unknown = map_header([c if isinstance(c, str) else "" for c in r])
        if sum(1 for k in cand if k) >= 2:
            keys, start = cand, i + 1
            result.unknown_columns = unknown
            if unknown:
                result.warnings.append("unknown columns ignored: %s" % ", ".join(unknown))
            break
    if keys is None:
        if header_required:
            result.refuse(first_rownum, "header_missing: the first row must name the columns (%s)" % ", ".join(TEMPLATE_COLUMNS))
            return result
        keys = list(HEADERLESS_ORDER)
        result.warnings.append("no header row: columns read as symbol, company, subject, date, link")
    have = set(k for k in keys if k)
    if not ({"date", "datetime"} & have):
        result.warnings.append("no date column: every item will need its publication date")
    if "source_url" not in have:
        result.warnings.append("no link column: every item will need its original https link")
    header_norm = [norm_header(c) if isinstance(c, str) else "" for c in (rows[start - 1] if start else [])]
    nse_table = {"symbol", "subject", "broadcast date/time"} <= set(header_norm)
    for j, r in enumerate(rows[start:], start=start):
        rownum = j + first_rownum
        if start and [norm_header(c) if isinstance(c, str) else "" for c in r][:len(header_norm)] == header_norm:
            continue                                     # header repeated mid-paste (copied across pages)
        d = _row_to_draft(keys, r, origin, rownum, default_kind, result, formula_cols=formula_map.get(j, ()))
        if d is None or d == "empty":
            continue
        if nse_table and not d["source_name"]:
            d["source_name"] = "NSE"
            d["warnings"].append("source name set to NSE (NSE announcements table)")
        if any(c not in ("", None) for c in r[len(keys):]):
            d["warnings"].append("extra cells beyond the known columns were ignored")
        result.drafts.append(d)
    return result


# --------------------------------------------------------------------------------------------------------------------------- public entry points

def _check_kind(default_kind):
    if default_kind not in KINDS:
        raise ValueError("default_kind must be one of %s" % (KINDS,))


def parse_form(fields, default_kind):
    """The Add-news form (a dict of field -> text). -> ParseResult with at most one draft."""
    _check_kind(default_kind)
    result = ParseResult()
    unknown = sorted(k for k in fields if k not in set(TEMPLATE_COLUMNS) | set(OPTIONAL_COLUMNS))
    if unknown:
        result.unknown_columns = unknown
        result.warnings.append("unknown form fields ignored: %s" % ", ".join(unknown))
    keys = [k for k in TEMPLATE_COLUMNS + OPTIONAL_COLUMNS]
    cells = [fields.get(k, "") for k in keys]
    d = _row_to_draft(keys, cells, "form", 1, default_kind, result)
    if d == "empty":
        result.refuse(1, "empty: nothing was entered")
    elif d is not None:
        result.drafts.append(d)
    return result


_BSE_HEAD = re.compile(r"^(?P<company>[^\t]+?)\s+-\s+(?P<code>\d{6})\s+-\s+(?P<subject>.+)$")
_BSE_TIME = re.compile(r"Exchange\s+Disseminated\s+Time\s*:?\s*(?P<dt>\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}(:\d{2})?)", re.I)
_BSE_RECV = re.compile(r"Exchange\s+Received\s+Time\s*:?\s*(?P<dt>\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}(:\d{2})?)", re.I)
_URL_RE = re.compile(r"https?://[^\s<>\"']+")


def _parse_bse_blocks(lines, default_kind, result):
    """BSE announcement page copy: a heading line 'Company - 500114 - Subject', detail lines, then the exchange time line."""
    blocks, cur = [], None
    for n, line in lines:
        m = _BSE_HEAD.match(line)
        if m:
            cur = {"row": n, "head": m, "body": []}
            blocks.append(cur)
        elif cur is not None:
            cur["body"].append(line)
    for b in blocks:
        body = "\n".join(b["body"])
        d = _new_draft("paste", b["row"])
        if len(body) + len(b["head"].group(0)) > MAX_ROW_CHARS:
            result.refuse(b["row"], "too_long: this announcement holds %d characters; paste the link and your summary, not the filing (limit %d)"
                          % (len(body) + len(b["head"].group(0)), MAX_ROW_CHARS))
            continue
        tm = _BSE_TIME.search(body) or _BSE_RECV.search(body)
        details = _BSE_TIME.sub("", _BSE_RECV.sub("", body))
        details = re.sub(r"Time\s+Taken\s*:?\s*\d{2}:\d{2}:\d{2}", "", details, flags=re.I)
        url = _URL_RE.search(details)
        if url:
            d["source_url"] = url.group(0).rstrip(".,;)")
            details = details.replace(url.group(0), "")
        d["kind"] = default_kind if default_kind != "media_news" else "exchange_announcement"
        d["company"] = T.one_line(b["head"].group("company"))
        d["source_headline"] = T.one_line(b["head"].group("subject"))
        d["source_text"] = T.clean(details)
        d["source_name"] = "BSE"
        d["warnings"].append("BSE scrip code %s is not an NSE symbol: pick the NSE symbol from the candidates" % b["head"].group("code"))
        if tm:
            d["published_at"], _, prob = parse_when(None, None, tm.group("dt"))
            if prob:
                d["warnings"].append(prob)
        else:
            d["warnings"].append("date_missing: add the publication date")
        if not d["source_url"]:
            d["warnings"].append("no link in the paste: add the original https link")
        result.drafts.append(d)
    return bool(blocks)


def _split_line(line, sep):
    if sep == "\t":
        return [c.strip().strip('"').strip() for c in line.split("\t")]
    if sep == "|":
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        return cells
    return [c.strip() for c in re.split(r"\s{2,}", line.strip())]


def parse_paste(text, default_kind):
    """The paste box. Accepts NSE announcement-table rows (tab-separated, with or without the header, including details cells that
    the browser broke over several lines), BSE announcement blocks, and spreadsheet rows (tab, pipe or wide-space separated)."""
    _check_kind(default_kind)
    result = ParseResult()
    if not text or not text.strip():
        result.refuse(0, "empty: nothing was pasted")
        return result
    if len(text) > MAX_PASTE_CHARS:
        result.refuse(0, "too_long: the paste holds %d characters (limit %d)" % (len(text), MAX_PASTE_CHARS))
        return result
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ")
    lines = [(i + 1, l.rstrip()) for i, l in enumerate(text.split("\n"))]
    nonblank = [(n, l) for n, l in lines if l.strip()]
    if not any("\t" in l for _, l in nonblank) and any(_BSE_HEAD.match(l.strip()) for _, l in nonblank):
        _parse_bse_blocks([(n, l.strip()) for n, l in nonblank], default_kind, result)
        _cap_rows(result)
        return result
    if any("\t" in l for _, l in nonblank):
        sep = "\t"
    elif sum(1 for _, l in nonblank if l.count("|") >= 2) >= max(1, len(nonblank) // 2):
        sep = "|"
    else:
        sep = "  "
    split = [(n, _split_line(l, sep)) for n, l in nonblank]
    if sep == "|":
        split = [(n, c) for n, c in split if not all(re.fullmatch(r":?-{2,}:?", x or "-") for x in c)]   # markdown rule rows
    # width = header width when there is a header, else the commonest width
    header_keys = None
    for _, cells in split[:5]:
        k, _ = map_header(cells)
        if sum(1 for x in k if x) >= 2:
            header_keys = k
            break
    width = len(header_keys) if header_keys else max((len(c) for _, c in split), default=0)
    # join rows the browser broke inside a cell: a short line continues the previous short row (tab pastes only)
    rows, nums = [], []
    for n, cells in split:
        if sep == "\t" and rows and len(rows[-1]) < width and len(cells) < width:
            rows[-1][-1] = (rows[-1][-1] + " " + cells[0]).strip()
            rows[-1].extend(cells[1:])
            continue
        rows.append(list(cells))
        nums.append(n)
    if len(rows) > MAX_PASTE_ROWS + 1:
        result.refuse(0, "too_many_rows: %d rows pasted (limit %d); split the paste" % (len(rows), MAX_PASTE_ROWS))
        return result
    # rows -> drafts, keeping paste line numbers
    sub = ParseResult()
    _rows_to_result(rows, "paste", default_kind, sub, header_required=False)
    for d in sub.drafts:
        idx = d["origin"]["row"] - 1
        d["origin"]["row"] = nums[idx] if 0 <= idx < len(nums) else d["origin"]["row"]
    for p in sub.problems:
        idx = p["row"] - 1
        p["row"] = nums[idx] if 0 <= idx < len(nums) else p["row"]
    result.drafts, result.problems, result.warnings, result.unknown_columns = sub.drafts, sub.problems, sub.warnings, sub.unknown_columns
    return result


def _cap_rows(result):
    if len(result.drafts) > MAX_PASTE_ROWS:
        result.drafts = []
        result.refuse(0, "too_many_rows: more than %d items pasted; split the paste" % MAX_PASTE_ROWS)


def _decode(data):
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return None, None


def parse_csv(data, default_kind):
    """.csv upload (bytes). Header row required. Delimiter: comma, semicolon or tab (detected from the header)."""
    _check_kind(default_kind)
    result = ParseResult()
    if len(data) > MAX_UPLOAD_BYTES:
        result.refuse(0, "too_large: %d bytes (limit 2 MB)" % len(data))
        return result
    text, enc = _decode(data)
    if text is None:
        result.refuse(0, "not_text: the file is not UTF-8 or Windows-1252 text")
        return result
    if enc == "cp1252":
        result.warnings.append("read as Windows-1252 (Excel's default CSV encoding)")
    if "\x00" in text:
        result.refuse(0, "not_text: the file holds binary data")
        return result
    first = text.split("\n", 1)[0]
    delim = max((",", ";", "\t"), key=lambda c: first.count(c))
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delim))
    except csv.Error as e:
        result.refuse(0, "csv_not_readable: %s" % e)
        return result
    rows = [r for r in rows if any(c.strip() for c in r)] if rows else []
    if not rows:
        result.refuse(0, "empty: the file has no rows")
        return result
    if len(rows) - 1 > MAX_UPLOAD_ROWS:
        result.refuse(0, "too_many_rows: %d data rows (limit %d)" % (len(rows) - 1, MAX_UPLOAD_ROWS))
        return result
    return _rows_to_result(rows, "csv", default_kind, result, header_required=True)


def parse_xlsx(data, default_kind):
    """.xlsx upload (bytes). First worksheet, header row required. Formulas are kept as their text and never evaluated."""
    _check_kind(default_kind)
    result = ParseResult()
    if len(data) > MAX_UPLOAD_BYTES:
        result.refuse(0, "too_large: %d bytes (limit 2 MB)" % len(data))
        return result
    try:
        cells, truncated = read_rows(data, max_rows=MAX_UPLOAD_ROWS + 1)
    except XlsxError as e:
        result.refuse(0, "xlsx_not_readable: %s" % e)
        return result
    if truncated:
        result.refuse(0, "too_many_rows: more than %d data rows (limit %d)" % (MAX_UPLOAD_ROWS, MAX_UPLOAD_ROWS))
        return result
    rows, formulas = [], {}
    for j, r in enumerate(cells):
        rows.append([c.value if c is not None else None for c in r])
        f = {i for i, c in enumerate(r) if c is not None and c.formula}
        if f:
            formulas[j] = f
    # drop fully empty rows but keep spreadsheet row numbers
    keep = [(j, r) for j, r in enumerate(rows) if any(v not in (None, "") for v in r)]
    if not keep:
        result.refuse(0, "empty: the first worksheet has no rows")
        return result
    sub = ParseResult()
    _rows_to_result([r for _, r in keep], "xlsx", default_kind, sub, header_required=True,
                    formula_map={i: formulas.get(j, set()) for i, (j, _) in enumerate(keep)})
    for d in sub.drafts:
        d["origin"]["row"] = keep[d["origin"]["row"] - 1][0] + 1
    for p in sub.problems:
        if p["row"]:
            p["row"] = keep[p["row"] - 1][0] + 1
    result.drafts, result.problems, result.warnings, result.unknown_columns = sub.drafts, sub.problems, sub.warnings, sub.unknown_columns
    return result
