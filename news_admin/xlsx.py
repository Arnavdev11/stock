"""
news_admin/xlsx.py - a small, read-only reader for the FIRST worksheet of an .xlsx file, using only the standard library.

Why not openpyxl: the reader needs nothing it offers, and a standard-library reader keeps the panel free of dependencies and lets the
offline test suite (which installs only pandas, requests and pyyaml) cover uploads fully.

Safety:
  * formulas are never evaluated and their cached results are ignored: a formula cell is returned as its formula text ("=...") with
    formula=True, so the caller can keep it as plain text and warn;
  * a DOCTYPE or ENTITY declaration in any part is refused (no entity expansion);
  * the archive is limited in member count and total uncompressed size, so a "zip bomb" is refused before parsing;
  * only the parts needed are read: workbook, its relationships, shared strings, styles and the first sheet.

Dates: a numeric cell whose number format is a date/time format becomes a datetime.date, datetime.time or datetime.datetime
(1900 and 1904 date systems both handled).
"""
import datetime as dt
import io
import re
import posixpath
import xml.etree.ElementTree as ET
import zipfile

MAX_MEMBERS = 300
MAX_UNCOMPRESSED = 40 * 1024 * 1024
_DOCTYPE_RE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.I)
_BUILTIN_DATE = set(range(14, 23)) | set(range(27, 37)) | set(range(45, 48)) | set(range(50, 59))
_BUILTIN_TIME_ONLY = {18, 19, 20, 21, 45, 46, 47}


class XlsxError(Exception):
    pass


class Cell:
    __slots__ = ("value", "formula")

    def __init__(self, value, formula=False):
        self.value, self.formula = value, formula

    def __repr__(self):
        return "Cell(%r%s)" % (self.value, ", formula" if self.formula else "")


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _parse(zf, name):
    try:
        data = zf.read(name)
    except KeyError:
        return None
    if _DOCTYPE_RE.search(data):
        raise XlsxError("refused: %s declares a DOCTYPE or ENTITY" % name)
    try:
        return ET.fromstring(data)
    except ET.ParseError as e:
        raise XlsxError("unreadable part %s: %s" % (name, e))


def _col_index(ref):
    m = re.match(r"([A-Z]+)", ref or "")
    if not m:
        return None
    n = 0
    for ch in m.group(1):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _format_kind(code):
    """'date' | 'time' | 'datetime' | None for a custom number format code."""
    s = re.sub(r'"[^"]*"', "", code or "")
    s = re.sub(r"\[[^\]]*\]", "", s)
    s = re.sub(r"\\.", "", s).lower()
    has_date = bool(re.search(r"[dy]", s)) or bool(re.search(r"m{3,}", s))
    has_time = bool(re.search(r"[hs]", s))
    if has_date and has_time:
        return "datetime"
    if has_date:
        return "date"
    if has_time:
        return "time"
    if "m" in s and re.fullmatch(r"[m/\-. ]+", s.strip()):
        return "date"
    return None


def _styles(zf):
    root = _parse(zf, "xl/styles.xml")
    if root is None:
        return []
    custom = {}
    for el in root.iter():
        if _local(el.tag) == "numFmt":
            try:
                custom[int(el.get("numFmtId"))] = el.get("formatCode", "")
            except (TypeError, ValueError):
                pass
    kinds = []
    for el in root.iter():
        if _local(el.tag) == "cellXfs":
            for xf in el:
                if _local(xf.tag) != "xf":
                    continue
                try:
                    fid = int(xf.get("numFmtId", "0"))
                except ValueError:
                    fid = 0
                if fid in custom:
                    kinds.append(_format_kind(custom[fid]))
                elif fid in _BUILTIN_DATE:
                    kinds.append("time" if fid in _BUILTIN_TIME_ONLY else ("datetime" if fid == 22 else "date"))
                else:
                    kinds.append(None)
            break
    return kinds


def _shared_strings(zf):
    root = _parse(zf, "xl/sharedStrings.xml")
    if root is None:
        return []
    out = []
    for si in root:
        if _local(si.tag) != "si":
            continue
        parts = []
        for el in si.iter():
            if _local(el.tag) == "t":
                parts.append(el.text or "")
            elif _local(el.tag) in ("rPh",):
                break
        out.append("".join(parts))
    return out


def _first_sheet(zf):
    wb = _parse(zf, "xl/workbook.xml")
    if wb is None:
        raise XlsxError("not an .xlsx workbook (xl/workbook.xml missing)")
    date1904 = False
    first_rid = None
    for el in wb.iter():
        t = _local(el.tag)
        if t == "workbookPr" and (el.get("date1904") or "").lower() in ("1", "true"):
            date1904 = True
        if t == "sheet" and first_rid is None:
            first_rid = next((v for k, v in el.attrib.items() if _local(k) == "id"), None)
    target = None
    rels = _parse(zf, "xl/_rels/workbook.xml.rels")
    if rels is not None and first_rid:
        for r in rels:
            if r.get("Id") == first_rid:
                target = r.get("Target", "")
                break
    if not target:
        target = "worksheets/sheet1.xml"
    path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
    if not path.startswith("xl/"):
        raise XlsxError("refused: worksheet path outside the workbook")
    return path, date1904


def _to_datetime(serial, kind, date1904):
    base = dt.datetime(1904, 1, 1) if date1904 else dt.datetime(1899, 12, 30)
    try:
        value = base + dt.timedelta(days=serial)
    except (OverflowError, ValueError):
        return serial
    value = value.replace(microsecond=0) if value.microsecond < 500000 else (value + dt.timedelta(seconds=1)).replace(microsecond=0)
    if kind == "time" or (kind == "datetime" and serial < 1):
        return value.time()
    if kind == "date" and value.time() == dt.time(0, 0):
        return value.date()
    return value


def read_rows(data, max_rows=None):
    """bytes of an .xlsx -> (rows, truncated). rows is a list of lists of Cell (or None for an empty cell), first worksheet only.
    Reading stops after `max_rows` rows; truncated is True when more rows existed."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise XlsxError("not an .xlsx file (not a zip archive)")
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_MEMBERS:
            raise XlsxError("refused: too many parts in the archive")
        if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED:
            raise XlsxError("refused: the workbook expands to more than %d MB" % (MAX_UNCOMPRESSED // (1024 * 1024)))
        strings = _shared_strings(zf)
        kinds = _styles(zf)
        path, date1904 = _first_sheet(zf)
        sheet = _parse(zf, path)
        if sheet is None:
            raise XlsxError("the first worksheet is missing")
        rows, truncated = [], False
        for row in sheet.iter():
            if _local(row.tag) != "row":
                continue
            if max_rows is not None and len(rows) >= max_rows:
                if any(_local(c.tag) == "c" and (len(c) or c.text) for c in row):
                    truncated = True
                    break
                continue
            cells = {}
            nxt = 0
            for c in row:
                if _local(c.tag) != "c":
                    continue
                idx = _col_index(c.get("r"))
                if idx is None:
                    idx = nxt
                nxt = idx + 1
                if idx > 200:
                    continue
                ctype = c.get("t", "n")
                f = v = None
                inline = []
                for ch in c:
                    t = _local(ch.tag)
                    if t == "f":
                        f = ch.text or ""
                    elif t == "v":
                        v = ch.text
                    elif t == "is":
                        inline.extend((x.text or "") for x in ch.iter() if _local(x.tag) == "t")
                if f is not None:
                    cells[idx] = Cell("=" + f if f else "=(shared formula)", formula=True)
                    continue
                if ctype == "s":
                    try:
                        val = strings[int(v)]
                    except (TypeError, ValueError, IndexError):
                        raise XlsxError("bad shared-string reference in cell %s" % c.get("r"))
                elif ctype == "inlineStr":
                    val = "".join(inline)
                elif ctype in ("str",):
                    val = v or ""
                elif ctype == "b":
                    val = v == "1"
                elif ctype == "e":
                    val = "#" + (v or "ERROR").lstrip("#")
                elif ctype == "d":
                    try:
                        val = dt.datetime.fromisoformat(v or "")
                    except ValueError:
                        val = v
                else:
                    if v is None or v == "":
                        continue
                    try:
                        num = float(v)
                    except ValueError:
                        val = v
                    else:
                        try:
                            kind = kinds[int(c.get("s", "0"))]
                        except (ValueError, IndexError):
                            kind = None
                        if kind:
                            val = _to_datetime(num, kind, date1904)
                        else:
                            val = int(num) if num.is_integer() and abs(num) < 1e15 else num
                cells[idx] = Cell(val)
            if cells:
                width = max(cells) + 1
                rows.append([cells.get(i) for i in range(width)])
            else:
                rows.append([])
        return rows, truncated
