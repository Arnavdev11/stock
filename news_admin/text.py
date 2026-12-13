"""
news_admin/text.py - text limits and the content checks shared by every input path.

  * hard limits (characters) for each field, including the 1,000-character cap on pasted source text
  * HTML, control-character and formula-character checks
  * the copy check: 8 or more consecutive words shared between the owner's headline/summary and the pasted source text
"""
import re
import unicodedata

# Field limits, in characters.
MAX_SOURCE_TEXT = 1000          # pasted source text per item; longer pastes are refused (a full filing or article must never be stored)
MAX_HEADLINE = 160
MAX_SUMMARY = 280               # "at most 2 lines"
MAX_SUMMARY_LINES = 2
MIN_SUMMARY = 20
MAX_SOURCE_NAME = 80
MAX_URL = 500
MAX_NOTE = 500
MAX_COMPANY = 120
COPY_RUN = 8                    # consecutive words that count as copying

_HTML_RE = re.compile(r"<\s*/?\s*[A-Za-z!?]|&(#\d+|#x[0-9A-Fa-f]+|[A-Za-z][A-Za-z0-9]{1,30});")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_WORD_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)
FORMULA_CHARS = ("=", "+", "-", "@")


def clean(value):
    """Cell/field value -> stripped str ('' for None). Normalises Unicode (NFC), non-breaking spaces and Windows line endings; keeps inner newlines."""
    if value is None:
        return ""
    s = unicodedata.normalize("NFC", str(value))
    s = s.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ").replace("​", "")
    s = s.replace("\t", " ")
    s = "\n".join(re.sub(r"[ ]{2,}", " ", line).strip() for line in s.split("\n"))
    return s.strip()


def one_line(value):
    """clean() and then collapse every newline into a space (headlines, names, links)."""
    return re.sub(r"\s+", " ", clean(value)).strip()


def has_html(s):
    return bool(_HTML_RE.search(s or ""))


def has_control_chars(s):
    return bool(_CTRL_RE.search(s or ""))


def starts_like_formula(s):
    return bool(s) and s[0] in FORMULA_CHARS and not re.fullmatch(r"[-+]?\d[\d,]*(\.\d+)?%?", s)


def words(s):
    """Lower-case word tokens used by the copy and duplicate checks (punctuation and case ignored)."""
    return [w.replace("’", "'").lower() for w in _WORD_RE.findall(unicodedata.normalize("NFKC", s or ""))]


def normalise_headline(s):
    return " ".join(words(s))


def copied_runs(own, source, run=COPY_RUN):
    """Every run of `run` or more consecutive words of `own` that also appears, in the same order, in `source`.
    Returns the longest non-overlapping runs as strings (empty list = no copying found)."""
    a, b = words(own), words(source)
    if len(a) < run or len(b) < run:
        return []
    grams = {tuple(b[i:i + run]) for i in range(len(b) - run + 1)}
    hits, i = [], 0
    while i <= len(a) - run:
        if tuple(a[i:i + run]) in grams:
            j = i + run
            # extend while the next window is still shared
            while j < len(a) and tuple(a[j - run + 1:j + 1]) in grams:
                j += 1
            hits.append(" ".join(a[i:j]))
            i = j
        else:
            i += 1
    return hits


def summary_problems(summary):
    """Blocking problems of the owner's summary (empty list = acceptable)."""
    p = []
    if not summary:
        return ["summary_missing: add your own reviewed summary (at most 2 lines)"]
    if len(summary) > MAX_SUMMARY:
        p.append("summary_too_long: %d characters, the limit is %d" % (len(summary), MAX_SUMMARY))
    lines = [l for l in summary.split("\n")]
    if len(lines) > MAX_SUMMARY_LINES:
        p.append("summary_too_many_lines: %d lines, the limit is %d" % (len(lines), MAX_SUMMARY_LINES))
    if any(not l.strip() for l in lines):
        p.append("summary_blank_line: remove the empty line")
    if len(summary) < MIN_SUMMARY:
        p.append("summary_too_short: at least %d characters" % MIN_SUMMARY)
    if has_html(summary):
        p.append("summary_has_html: plain text only")
    if has_control_chars(summary):
        p.append("summary_has_control_characters")
    if re.search(r"https?://|www\.", summary, re.I):
        p.append("summary_has_link: put the link in the source link field only")
    return p


def headline_problems(headline):
    p = []
    if not headline:
        return ["headline_missing"]
    if len(headline) > MAX_HEADLINE:
        p.append("headline_too_long: %d characters, the limit is %d" % (len(headline), MAX_HEADLINE))
    if "\n" in headline:
        p.append("headline_has_line_break")
    if has_html(headline):
        p.append("headline_has_html: plain text only")
    if has_control_chars(headline):
        p.append("headline_has_control_characters")
    return p
