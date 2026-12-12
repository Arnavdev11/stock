"""
news_admin/process.py - one draft -> one pending item, with every check applied.

prepare(draft, directory, existing=(), now=None, rights_downgrade=False) returns the internal item (schema.ITEM_KEYS):

  stream / source_type   from the kind (announcements and company releases -> Corporate Announcements; official press releases and
                         media news -> Business & Market Headlines)
  company                verified NSE symbol (or ISIN), market-wide for headlines, or up to 3 name candidates to pick from
  headline               the owner's wording; for exchange, company and official items the published subject may be used as is,
                         but a media headline must be the owner's own and must differ from the publisher's
  summary                the owner's own text (at most 2 lines / 280 characters); never generated here
  categories             the owner's list, or the suggestions when none was given (always editable)
  rights                 Blocked / Review / Clear (rights.assess), with the copy-check findings
  problems               blocking: the item cannot be approved while any remain
  warnings               for the owner's attention; not blocking
  duplicates             same link, or same symbol + headline within 3 days, against `existing` items

The item is always created in state "pending". Nothing is stored, exported or published here.
"""
import datetime as dt
import hashlib
import re

from . import SCHEMA_VERSION
from . import text as T
from . import categories as C
from . import duplicates as D
from . import rights as R
from .schema import KIND_STREAM, KIND_SOURCE_TYPE, KINDS

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
OLD_ITEM_DAYS = 365


def now_ist():
    return dt.datetime.now(IST).replace(microsecond=0)


def stamp(t):
    return t.astimezone(IST).replace(microsecond=0, tzinfo=None).isoformat() + "+05:30"


def item_id(kind, source_url, published_at, headline):
    """Stable id: the same link, date and headline always give the same id (re-pasting cannot create a second record silently)."""
    key = "\x1f".join([kind, D.normalise_url(source_url) if source_url else "", (published_at or "")[:10], T.normalise_headline(headline)])
    return "n_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]


_PROPOSED = re.compile(r"\b(propos(ed|es|al)|in-?principle|subject to (shareholder|regulatory|statutory|requisite)? ?approvals?|plans? to|intends? to|considering|to consider|will consider|board meeting to)\b", re.I)
_DONE = re.compile(r"\b(completed|completes|has acquired|acquired|concluded|consummated|closed the (deal|acquisition))\b", re.I)
_REVENUE = re.compile(r"\brevenues?\b", re.I)


def _status_word_warnings(item):
    """Proposed / board-approved / completed must be kept as the source states them; an order is never revenue."""
    w = []
    src = " ".join([item["source_headline"], item["source_text"]])
    own = " ".join([item["headline"], item["summary"]])
    if _PROPOSED.search(src) and _DONE.search(own) and not _DONE.search(src):
        w.append("status_word: the source describes this as proposed or subject to approval, but your text says completed")
    if "Orders and Contracts" in item["categories"] and _REVENUE.search(own) and not _REVENUE.search(src):
        w.append("order_not_revenue: an order is an order received, not revenue; reword")
    return w


def prepare(draft, directory, existing=(), now=None, rights_downgrade=False):
    now = now or now_ist()
    problems, warnings = [], list(draft.get("warnings") or [])
    kind = draft.get("kind")
    if kind not in KINDS:
        raise ValueError("draft kind must be one of %s" % (KINDS,))
    stream, source_type = KIND_STREAM[kind], KIND_SOURCE_TYPE[kind]

    source_headline = T.one_line(draft.get("source_headline"))
    headline = T.one_line(draft.get("headline"))
    if not headline and source_headline:
        if kind == "media_news":
            problems.append("headline_own_wording_needed: write your own headline for a media item (the publisher's is kept privately)")
        else:
            headline = source_headline
            warnings.append("headline taken from the published subject; edit it if you want your own wording")
    summary = T.clean(draft.get("summary"))
    source_text = T.clean(draft.get("source_text"))
    source_name = T.one_line(draft.get("source_name"))
    source_url = T.one_line(draft.get("source_url"))
    note = T.clean(draft.get("note"))

    if len(source_text) > T.MAX_SOURCE_TEXT:
        # parsing already refuses these; a direct caller must not get past it either
        raise ValueError("source text over %d characters must be refused before processing" % T.MAX_SOURCE_TEXT)
    if headline or not source_headline or kind != "media_news":
        problems += T.headline_problems(headline)
    problems += T.summary_problems(summary)
    if len(source_name) > T.MAX_SOURCE_NAME:
        problems.append("source_name_too_long")
    if T.has_html(source_name):
        problems.append("source_name_has_html")
    if len(source_url) > T.MAX_URL:
        problems.append("link_too_long")
    if len(note) > T.MAX_NOTE:
        problems.append("note_too_long: at most %d characters" % T.MAX_NOTE)

    # company / symbol
    res = directory.resolve(draft.get("symbol", ""), draft.get("isin", ""), draft.get("company", ""),
                            market_wide_allowed=(stream == "business_market_headlines"))
    company = res["company"]
    market_wide = res["status"] == "market_wide"
    problems += res["problems"] if (stream == "corporate_announcements" or res["status"] in ("conflict", "not_found")) else []
    if stream == "business_market_headlines" and res["status"] not in ("conflict", "not_found"):
        warnings += [p for p in res["problems"] if p not in problems]
    if res["status"] == "candidates":
        problems.append("pick_company: choose one of %s%s" % (", ".join(c["symbol"] for c in res["candidates"]),
                                                             " or mark it market-wide" if stream == "business_market_headlines" else ""))
    if stream == "corporate_announcements" and res["status"] == "missing" and not res["problems"]:
        problems.append("symbol_required: corporate announcements need a verified NSE symbol")
    if market_wide and (draft.get("company") or "").strip() and not T.one_line(draft.get("company")).upper() in ("MARKET-WIDE", "MARKET WIDE"):
        warnings.append("company name %r matched nothing in the directory: shown as market-wide" % T.one_line(draft.get("company")))

    # date
    published_at = draft.get("published_at")
    time_known = bool(published_at and "T" in published_at)
    if not published_at:
        problems.append("publication_date_missing: add the date (and time, IST) the source published it")
    else:
        when = dt.datetime.fromisoformat(published_at) if time_known else dt.datetime.fromisoformat(published_at + "T00:00:00+05:30")
        if (when.date() if not time_known else when) > (now.date() if not time_known else now):
            problems.append("publication_in_future: %s is after now" % published_at)
        elif (now.date() - when.date()).days > OLD_ITEM_DAYS:
            warnings.append("old_item: published more than a year ago")

    # categories
    suggestions = C.suggest(stream, headline, source_headline, source_text, summary)
    given, unknown = C.parse_list(draft.get("categories", ""))
    if unknown:
        problems.append("category_not_known: %s (use the 14 categories)" % ", ".join(unknown))
    categories = given or [s["category"] for s in suggestions]
    routine = C.is_routine(headline, source_headline, source_text)
    if routine:
        warnings.append("routine_filing: trading-window, newspaper-advert or investor-meet notices are usually skipped")

    # copy check -> rights
    copy = []
    corpus = "\n".join(x for x in (source_text, source_headline if kind == "media_news" else "") if x)
    for field, own in (("summary", summary), ("headline", headline)):
        for run in T.copied_runs(own, corpus):
            copy.append("copy_check_%s: %d+ consecutive words copied from the source: \"%s\"" % (field, T.COPY_RUN, run[:120]))
    if kind == "media_news" and headline and source_headline and T.normalise_headline(headline) == T.normalise_headline(source_headline):
        copy.append("copy_check_headline: identical to the publisher's headline; reword it")
    if source_headline and summary and T.normalise_headline(summary) == T.normalise_headline(source_headline) and kind == "media_news":
        copy.append("copy_check_summary: the summary is the publisher's headline")
    rights = R.assess(source_type, source_url, source_name, copy_problems=copy, downgrade=rights_downgrade)

    item = {
        "schema_version": SCHEMA_VERSION,
        "id": item_id(kind, source_url, published_at, headline or source_headline),
        "kind": kind,
        "stream": stream,
        "source_type": source_type,
        "state": "pending",
        "headline": headline,
        "source_headline": source_headline,
        "summary": summary,
        "categories": categories,
        "category_suggestions": suggestions,
        "routine": routine,
        "company": company,
        "market_wide": market_wide,
        "symbol_status": res["status"],
        "symbol_candidates": res["candidates"],
        "source_name": source_name,
        "source_url": source_url,
        "source_text": source_text,
        "published_at": published_at,
        "time_known": time_known,
        "added_at": stamp(now),
        "note": note,
        "rights": rights,
        "rights_review": None,
        "problems": [],
        "warnings": [],
        "duplicates": [],
        "origin": dict(draft.get("origin") or {"input": "unknown", "row": 0}),
        "approved_at": None,
        "rejection_reason": None,
        "published_on": None,
    }
    if rights["status"] == R.BLOCKED:
        problems += [r for r in rights["reasons"] if r not in problems]
    warnings += _status_word_warnings(item)
    item["duplicates"] = D.find(item, existing)
    if item["duplicates"]:
        warnings.append("possible_duplicate: %s" % ", ".join("%s (%s)" % (d["id"], d["reason"]) for d in item["duplicates"]))
    # keep order, drop repeats
    item["problems"] = list(dict.fromkeys(problems))
    item["warnings"] = list(dict.fromkeys(warnings))
    return item


def prepare_all(drafts, directory, existing=(), now=None):
    """A batch: every item is also checked against the items before it in the same batch (a paste can hold the same row twice)."""
    out = []
    pool = list(existing)
    for d in drafts:
        it = prepare(d, directory, pool, now=now)
        out.append(it)
        pool.append(it)
    return out


def can_approve(item, review_ticked=False):
    """(allowed, reasons). Approve stays disabled while any blocking problem remains, and for a Review item until the rights tick."""
    why = list(item["problems"])
    if item["rights"]["status"] == R.BLOCKED and not why:
        why.append("rights_blocked")
    if item["rights"]["status"] == R.REVIEW and not (review_ticked or item.get("rights_review")):
        why.append("rights_review_needed: tick \"I have reviewed the rights for this item\"")
    return (not why), why
