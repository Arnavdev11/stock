"""
news_admin/duplicates.py - duplicate detection.

An item is a likely duplicate of another when
  * the same original link appears again (any date; links are normalised: scheme/host case, default port, trailing slash,
    fragment and common tracking parameters ignored), or
  * the same NSE symbol (or both market-wide) and the same normalised headline appear within 3 days of each other.

Duplicates are flagged as warnings for the owner, never dropped automatically.
"""
import datetime as dt
import urllib.parse

from .text import normalise_headline

WINDOW_DAYS = 3
_TRACKING = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid")


def normalise_url(url):
    try:
        p = urllib.parse.urlsplit((url or "").strip())
    except ValueError:
        return (url or "").strip().lower()
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    port = p.port if p.port and p.port not in (80, 443) else None
    netloc = host + (":%d" % port if port else "")
    path = p.path.rstrip("/") or "/"
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)
         if not any(k.lower() == t or (t.endswith("_") and k.lower().startswith(t)) for t in _TRACKING)]
    q.sort()
    return urllib.parse.urlunsplit(("https", netloc, path, urllib.parse.urlencode(q), ""))


def _day(published_at):
    try:
        return dt.date.fromisoformat((published_at or "")[:10])
    except ValueError:
        return None


def _key(item):
    sym = (item.get("company") or {}).get("symbol") if item.get("company") else None
    return sym or ("MARKET-WIDE" if item.get("market_wide") else None)


def find(item, others, window_days=WINDOW_DAYS):
    """-> list of {id, reason} for every item in `others` that `item` duplicates (the item itself is skipped by id)."""
    out = []
    url = normalise_url(item.get("source_url"))
    head = normalise_headline(item.get("headline"))
    key = _key(item)
    day = _day(item.get("published_at"))
    for o in others:
        if o.get("id") == item.get("id"):
            continue
        reason = None
        if url and url == normalise_url(o.get("source_url")):
            reason = "same_link"
        elif head and key and key == _key(o) and head == normalise_headline(o.get("headline")):
            od = _day(o.get("published_at"))
            if day and od and abs((day - od).days) <= window_days:
                reason = "same_symbol_and_headline_within_%d_days" % window_days
        if reason:
            out.append({"id": o.get("id"), "reason": reason})
    return out
