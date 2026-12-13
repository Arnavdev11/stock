"""
news_admin/rights.py - the rights status every item gets before it can be approved.

Manual submission does NOT grant republication rights. Every item therefore gets one of:

  Blocked  missing link or attribution, a link that is not an https link to the original, the copy check failed,
           or a media headline identical to the publisher's. Cannot be approved until fixed.
  Review   the default for NSE/BSE announcements, media items, SEBI material, other government/regulator sources whose terms
           are not recorded, and any unknown source. Approve only after the owner ticks "I have reviewed the rights for this item".
  Clear    only source types with known reuse terms: PIB releases (pib.gov.in), and company press releases on the company's own
           site (not on an exchange, media or link-shortener host). Attribution is still required. The owner can always downgrade.

The terms notes are short reminders recorded in the Stage 1 validation (11 Dec 2026); they are not legal advice.
"""
import urllib.parse

BLOCKED, REVIEW, CLEAR = "blocked", "review", "clear"

EXCHANGE_HOSTS = ("nseindia.com", "nseindia.in", "nsearchives.nseindia.com", "archives.nseindia.com", "bseindia.com")
PIB_HOSTS = ("pib.gov.in", "pib.nic.in")
SEBI_HOSTS = ("sebi.gov.in",)
SHORTENER_HOSTS = ("bit.ly", "t.co", "tinyurl.com", "goo.gl", "ow.ly", "buff.ly", "lnkd.in", "rb.gy", "cutt.ly", "is.gd", "shorturl.at")
REDIRECT_HOSTS = ("google.com", "news.google.com", "l.facebook.com", "lm.facebook.com", "out.reddit.com")
MEDIA_HOSTS = ("economictimes.indiatimes.com", "indiatimes.com", "livemint.com", "business-standard.com", "moneycontrol.com",
               "thehindubusinessline.com", "financialexpress.com", "reuters.com", "bloomberg.com", "ndtvprofit.com", "cnbctv18.com",
               "zeebiz.com", "thehindu.com", "hindustantimes.com", "timesofindia.indiatimes.com", "businesstoday.in", "fortuneindia.com",
               "outlookbusiness.com", "bqprime.com", "financialexpress.com", "indianexpress.com", "deccanherald.com")

TERMS_NOTES = {
    "nse": "NSE terms of use, Clause 8: no display, publication or hyperlinking of NSE content without NSE's prior written permission. "
           "Clause 9: no systematic or automated collection.",
    "bse": "BSE disseminates announcements 'as is'; its disclaimer bars reproduction without prior written permission.",
    "sebi": "SEBI website policy: linking is free (open in a new window, never framed); reproducing text needs permission by email and attribution.",
    "pib": "PIB: material may be reproduced free of charge without prior approval, with attribution; third-party material inside a release is excluded.",
    "media": "Publisher's terms apply. Show only your own headline wording and summary with a link; never the article text or images.",
    "government": "Government or regulator source whose reuse terms are not recorded here: check the site's copyright or reuse policy.",
    "company": "Company press release on the company's own site: link and attribute; do not copy the release text.",
    "unknown": "Unknown source: check who published it and their reuse terms before approving.",
}


def host_of(url):
    try:
        h = urllib.parse.urlsplit(url or "").hostname or ""
    except ValueError:
        return ""
    return h.lower().rstrip(".")


def host_in(host, domains):
    return any(host == d or host.endswith("." + d) for d in domains)


def link_problems(url):
    """Blocking problems of the original link (empty list = acceptable)."""
    if not url:
        return ["link_missing: every item needs the original https link"]
    p = []
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return ["link_not_valid: %s" % url[:80]]
    if parts.scheme != "https":
        p.append("link_not_https: the original link must start with https://")
    host = (parts.hostname or "").lower()
    if not host or "." not in host:
        p.append("link_has_no_host")
    if parts.username or parts.password:
        p.append("link_has_credentials")
    if any(c.isspace() for c in url):
        p.append("link_has_spaces")
    if host_in(host, SHORTENER_HOSTS) or (host_in(host, REDIRECT_HOSTS) and (parts.path.startswith("/url") or "url=" in parts.query)):
        p.append("link_not_original: use the original page, not a shortened or redirect link")
    return p


def source_family(source_type, url, source_name=""):
    """Which terms family the item belongs to: nse | bse | sebi | pib | media | government | company | unknown."""
    host = host_of(url)
    name = (source_name or "").strip().lower()
    if host_in(host, ("bseindia.com",)) or name in ("bse", "bse ltd", "bse limited"):
        return "bse"
    if host_in(host, EXCHANGE_HOSTS) or name in ("nse", "national stock exchange", "nse india"):
        return "nse"
    if host_in(host, SEBI_HOSTS) or name == "sebi":
        return "sebi"
    if host_in(host, PIB_HOSTS) or name in ("pib", "press information bureau"):
        return "pib"
    if source_type == "media" or host_in(host, MEDIA_HOSTS):
        return "media"
    if source_type == "government_regulator":
        return "government"
    if source_type == "company_release":
        return "company"
    return "unknown"


def assess(source_type, url, source_name, copy_problems=(), downgrade=False):
    """-> {status, family, reasons, terms_note}. `copy_problems` are the copy-check / identical-headline findings."""
    reasons = []
    if not (source_name or "").strip():
        reasons.append("attribution_missing: add the source name")
    reasons += link_problems(url)
    reasons += list(copy_problems)
    fam = source_family(source_type, url, source_name)
    note = TERMS_NOTES[fam]
    if reasons:
        return {"status": BLOCKED, "family": fam, "reasons": reasons, "terms_note": note}
    host = host_of(url)
    clear = False
    if fam == "pib" and host_in(host, PIB_HOSTS):
        clear = True
    elif fam == "company" and source_type == "company_release" and not (host_in(host, EXCHANGE_HOSTS) or host_in(host, MEDIA_HOSTS)
                                                                          or host_in(host, SHORTENER_HOSTS) or host_in(host, PIB_HOSTS) or host_in(host, SEBI_HOSTS)):
        clear = True
    if clear and not downgrade:
        return {"status": CLEAR, "family": fam, "reasons": [], "terms_note": note}
    why = "downgraded_by_owner" if (clear and downgrade) else "rights_unclear_for_%s" % fam
    return {"status": REVIEW, "family": fam, "reasons": [why], "terms_note": note}
