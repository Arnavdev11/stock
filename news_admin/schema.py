"""
news_admin/schema.py - vocabularies, the internal item check, the publishability check and the strict public-record validator.

Three layers:
  check_item(item)         the internal (private) record produced by process.prepare(): every key present and well typed.
  publish_problems(item)   whether an APPROVED item may be exported: state, rights, review tick, symbol, summary, link.
  validate_public(record)  the record that would leave the owner's computer: exactly PUBLIC_FIELDS, nothing else, every value checked.
                           The same rules are written down as JSON Schema in public_item.schema.json (a test keeps the two in step).

Nothing in this phase exports or publishes anything; these functions only check.
"""
import datetime as dt
import json
import os
import re

from . import SCHEMA_VERSION
from . import text as T
from .categories import CATEGORIES
from .rights import BLOCKED, REVIEW, CLEAR, link_problems

KINDS = ("exchange_announcement", "company_press_release", "official_press_release", "media_news")
STREAMS = ("corporate_announcements", "business_market_headlines")
SOURCE_TYPES = ("exchange_filing", "company_release", "government_regulator", "media")
KIND_STREAM = {
    "exchange_announcement": "corporate_announcements",
    "company_press_release": "corporate_announcements",
    "official_press_release": "business_market_headlines",
    "media_news": "business_market_headlines",
}
KIND_SOURCE_TYPE = {
    "exchange_announcement": "exchange_filing",
    "company_press_release": "company_release",
    "official_press_release": "government_regulator",
    "media_news": "media",
}
STATES = ("pending", "approved", "rejected", "published", "withdrawn")
SYMBOL_STATUSES = ("verified", "market_wide", "candidates", "not_found", "conflict", "missing")
RIGHTS_STATUSES = (BLOCKED, REVIEW, CLEAR)

PUBLIC_FIELDS = ("schema_version", "id", "stream", "headline", "summary", "categories", "company", "symbol", "source_name",
                 "source_type", "url", "published_at", "approved_at")
PRIVATE_ONLY = ("source_text", "source_headline", "note", "rights", "rights_review", "problems", "warnings", "duplicates", "origin",
                "added_at", "state", "symbol_candidates", "category_suggestions", "rejection_reason", "routine", "published_on")
ITEM_KEYS = ("schema_version", "id", "kind", "stream", "source_type", "state", "headline", "source_headline", "summary", "categories",
             "category_suggestions", "routine", "company", "market_wide", "symbol_status", "symbol_candidates", "source_name", "source_url",
             "source_text", "published_at", "time_known", "added_at", "note", "rights", "rights_review", "problems", "warnings",
             "duplicates", "origin", "approved_at", "rejection_reason", "published_on")

ID_RE = re.compile(r"^n_[0-9a-f]{20}$")
PUBLISHED_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}:\d{2}\+05:30)?$")
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+05:30$")
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9&\-]{0,19}$")
SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public_item.schema.json")


def _valid_stamp(s, rx):
    if not (isinstance(s, str) and rx.match(s)):
        return False
    try:
        if len(s) == 10:
            dt.date.fromisoformat(s)
        else:
            dt.datetime.fromisoformat(s)
    except ValueError:
        return False
    return True


def check_item(item):
    """Structural problems of an internal item (empty list = well formed). Content problems live in item['problems']."""
    if not isinstance(item, dict):
        return ["item must be an object"]
    p = []
    keys = set(item)
    if keys != set(ITEM_KEYS):
        p.append("keys differ (extra: %s, missing: %s)" % (sorted(keys - set(ITEM_KEYS)), sorted(set(ITEM_KEYS) - keys)))
        return p
    if item["schema_version"] != SCHEMA_VERSION:
        p.append("schema_version must be %d" % SCHEMA_VERSION)
    if not (isinstance(item["id"], str) and ID_RE.match(item["id"])):
        p.append("id not valid")
    if item["kind"] not in KINDS:
        p.append("kind not valid")
    elif item["stream"] != KIND_STREAM[item["kind"]] or item["source_type"] != KIND_SOURCE_TYPE[item["kind"]]:
        p.append("stream/source_type do not match the kind")
    if item["state"] not in STATES:
        p.append("state not valid")
    if item["symbol_status"] not in SYMBOL_STATUSES:
        p.append("symbol_status not valid")
    if not isinstance(item["market_wide"], bool) or not isinstance(item["time_known"], bool) or not isinstance(item["routine"], bool):
        p.append("market_wide/time_known/routine must be booleans")
    if item["company"] is not None and not (isinstance(item["company"], dict) and set(item["company"]) == {"symbol", "isin", "name"}):
        p.append("company must be null or {symbol, isin, name}")
    if item["market_wide"] and item["company"] is not None:
        p.append("a market-wide item cannot name a company")
    if not (isinstance(item["categories"], list) and all(c in CATEGORIES for c in item["categories"])):
        p.append("categories must be a list of known categories")
    if not isinstance(item["rights"], dict) or item["rights"].get("status") not in RIGHTS_STATUSES:
        p.append("rights.status not valid")
    for k in ("problems", "warnings", "duplicates", "symbol_candidates", "category_suggestions"):
        if not isinstance(item[k], list):
            p.append("%s must be a list" % k)
    for k in ("headline", "source_headline", "summary", "source_name", "source_url", "source_text", "note"):
        if not isinstance(item[k], str):
            p.append("%s must be a string" % k)
    if isinstance(item.get("source_text"), str) and len(item["source_text"]) > T.MAX_SOURCE_TEXT:
        p.append("source_text over %d characters" % T.MAX_SOURCE_TEXT)
    if item["published_at"] is not None and not _valid_stamp(item["published_at"], PUBLISHED_RE):
        p.append("published_at not valid")
    if not _valid_stamp(item["added_at"], STAMP_RE):
        p.append("added_at not valid")
    rr = item["rights_review"]
    if rr is not None and not (isinstance(rr, dict) and rr.get("ticked") is True and _valid_stamp(rr.get("at"), STAMP_RE)):
        p.append("rights_review must be null or {ticked: true, at, note}")
    if item["approved_at"] is not None and not _valid_stamp(item["approved_at"], STAMP_RE):
        p.append("approved_at not valid")
    if item["state"] in ("approved", "published") and item["approved_at"] is None:
        p.append("an approved item needs approved_at")
    if item["state"] == "rejected" and not (isinstance(item["rejection_reason"], str) and item["rejection_reason"].strip()):
        p.append("a rejected item needs a rejection reason")
    if item["published_on"] is not None and not _valid_stamp(item["published_on"], STAMP_RE):
        p.append("published_on not valid")
    return p


def publish_problems(item, approved_at=None):
    """Why an item may NOT be exported (empty list = it may). Used by the later export step; refuses the whole batch on any problem."""
    p = check_item(item)
    if p:
        return ["malformed: " + x for x in p]
    if item["state"] != "approved":
        p.append("not_approved: only approved items are published (state is %s)" % item["state"])
    if item["problems"]:
        p.append("has_blocking_problems: %s" % "; ".join(item["problems"][:3]))
    r = item["rights"]["status"]
    if r == BLOCKED:
        p.append("rights_blocked")
    if r == REVIEW and not item["rights_review"]:
        p.append("rights_review_not_ticked")
    if item["stream"] == "corporate_announcements" and item["symbol_status"] != "verified":
        p.append("symbol_not_verified: corporate announcements need a verified NSE symbol")
    if item["stream"] == "business_market_headlines" and item["symbol_status"] not in ("verified", "market_wide"):
        p.append("company_not_settled: pick a verified symbol or mark the item market-wide")
    if not item["categories"]:
        p.append("categories_missing")
    if item["published_at"] is None:
        p.append("publication_date_missing")
    if not p:
        rec = public_record(item, approved_at or item["approved_at"])
        p += ["public_record: " + x for x in validate_public(rec)]
    return p


def public_record(item, approved_at):
    """The public view of an item: PUBLIC_FIELDS only. Private fields are dropped here and nowhere else."""
    comp = item["company"]
    return {
        "schema_version": SCHEMA_VERSION,
        "id": item["id"],
        "stream": item["stream"],
        "headline": item["headline"],
        "summary": item["summary"],
        "categories": list(item["categories"]),
        "company": comp["name"] if comp else None,
        "symbol": comp["symbol"] if comp else None,
        "source_name": item["source_name"],
        "source_type": item["source_type"],
        "url": item["source_url"],
        "published_at": item["published_at"],
        "approved_at": approved_at,
    }


def validate_public(rec):
    """Strict validator of one public record (empty list = valid). Any field outside PUBLIC_FIELDS is refused."""
    if not isinstance(rec, dict):
        return ["record must be an object"]
    p = []
    keys = set(rec)
    if keys != set(PUBLIC_FIELDS):
        extra, missing = sorted(keys - set(PUBLIC_FIELDS)), sorted(set(PUBLIC_FIELDS) - keys)
        if extra:
            p.append("private_or_unknown_fields: %s" % extra)
        if missing:
            p.append("missing_fields: %s" % missing)
        return p
    if rec["schema_version"] != SCHEMA_VERSION:
        p.append("schema_version must be %d" % SCHEMA_VERSION)
    if not (isinstance(rec["id"], str) and ID_RE.match(rec["id"])):
        p.append("id not valid")
    if rec["stream"] not in STREAMS:
        p.append("stream not valid")
    if rec["source_type"] not in SOURCE_TYPES:
        p.append("source_type not valid")
    for k in ("headline", "summary", "source_name", "url"):
        if not isinstance(rec[k], str):
            p.append("%s must be a string" % k)
    if p:
        return p
    p += T.headline_problems(rec["headline"])
    p += T.summary_problems(rec["summary"])
    if not rec["source_name"].strip() or len(rec["source_name"]) > T.MAX_SOURCE_NAME or T.has_html(rec["source_name"]) or T.has_control_chars(rec["source_name"]):
        p.append("source_name missing or not plain text")
    if len(rec["url"]) > T.MAX_URL:
        p.append("url too long")
    p += link_problems(rec["url"])
    cats = rec["categories"]
    if not (isinstance(cats, list) and cats and len(cats) == len(set(cats)) and all(c in CATEGORIES for c in cats)):
        p.append("categories must be a non-empty list of distinct known categories")
    sym, comp = rec["symbol"], rec["company"]
    if (sym is None) != (comp is None):
        p.append("symbol and company must both be set or both be null")
    if sym is not None and not (isinstance(sym, str) and SYMBOL_RE.match(sym)):
        p.append("symbol not valid")
    if comp is not None and not (isinstance(comp, str) and comp.strip() and len(comp) <= T.MAX_COMPANY and not T.has_html(comp)):
        p.append("company not valid")
    if rec["stream"] == "corporate_announcements" and sym is None:
        p.append("corporate announcements need a symbol")
    if rec["stream"] == "corporate_announcements" and rec["source_type"] not in ("exchange_filing", "company_release"):
        p.append("source_type does not belong to corporate announcements")
    if rec["stream"] == "business_market_headlines" and rec["source_type"] not in ("government_regulator", "media"):
        p.append("source_type does not belong to business and market headlines")
    if not _valid_stamp(rec["published_at"], PUBLISHED_RE):
        p.append("published_at not valid")
    if not _valid_stamp(rec["approved_at"], STAMP_RE):
        p.append("approved_at not valid")
    return p


def load_json_schema():
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        return json.load(f)
