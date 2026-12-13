"""
news_admin/categories.py - the 14 news categories and the keyword rules that SUGGEST them.

Suggestions are only a starting point: the owner can change them on every card. More than one category is allowed. Every suggestion
names the rule that fired, so a wrong suggestion can be traced to one line of RULES and fixed with a test.
No sentiment is ever assigned, and an order is labelled an order, never revenue.
"""
import re

CATEGORIES = (
    "Financial Results",
    "Orders and Contracts",
    "Acquisitions and Mergers",
    "Fundraising",
    "Dividends and Corporate Actions",
    "Insider and Promoter Transactions",
    "Credit Ratings",
    "Management Changes",
    "Capex and Expansion",
    "Legal and Regulatory",
    "Bulk and Block Deals",
    "Government and Policy",
    "Economy and Markets",
    "Other Material Announcements",
)
FALLBACK = {"corporate_announcements": "Other Material Announcements", "business_market_headlines": "Economy and Markets"}

_ALIASES = {
    "results": "Financial Results", "financial results": "Financial Results", "earnings": "Financial Results",
    "orders": "Orders and Contracts", "order": "Orders and Contracts", "contracts": "Orders and Contracts", "order win": "Orders and Contracts",
    "acquisition": "Acquisitions and Mergers", "acquisitions": "Acquisitions and Mergers", "merger": "Acquisitions and Mergers", "m&a": "Acquisitions and Mergers",
    "fundraise": "Fundraising", "fund raising": "Fundraising", "fundraising": "Fundraising",
    "dividend": "Dividends and Corporate Actions", "dividends": "Dividends and Corporate Actions", "corporate actions": "Dividends and Corporate Actions",
    "corporate action": "Dividends and Corporate Actions",
    "insider": "Insider and Promoter Transactions", "promoter": "Insider and Promoter Transactions", "insider trading": "Insider and Promoter Transactions",
    "rating": "Credit Ratings", "ratings": "Credit Ratings", "credit rating": "Credit Ratings",
    "management": "Management Changes", "management change": "Management Changes", "kmp": "Management Changes",
    "capex": "Capex and Expansion", "expansion": "Capex and Expansion",
    "legal": "Legal and Regulatory", "regulatory": "Legal and Regulatory", "regulation": "Legal and Regulatory",
    "deals": "Bulk and Block Deals", "bulk deal": "Bulk and Block Deals", "block deal": "Bulk and Block Deals",
    "policy": "Government and Policy", "government": "Government and Policy",
    "economy": "Economy and Markets", "markets": "Economy and Markets", "market": "Economy and Markets", "macro": "Economy and Markets",
    "other": "Other Material Announcements",
}

# (category, rule id, pattern). Applied to the headline, the pasted subject/source text and the summary, case-insensitively.
RULES = (
    ("Financial Results", "results_words", r"\b(financial results?|quarterly results?|q[1-4]\s?(fy)?\d{0,4} results?|audited results?|unaudited results?|net profit|earnings)\b"),
    ("Orders and Contracts", "order_words", r"\b(order (win|received|inflow|book)|receipt of (an? )?orders?|(receives?|received|bags?|bagged|wins?|won|secures?|secured) (an? |the )?([\w-]+ ){0,3}(orders?|contracts?)|awarded? (an? )?(order|contract)|award of order|letter of (award|intent)|contracts? (worth|won|awarded)|work orders?|purchase orders?|bagging)\b"),
    ("Acquisitions and Mergers", "acquisition_words", r"\b(acquisitions?|acquires?|acquired|to acquire|takeover|amalgamation|merger|merge|demerger|scheme of arrangement|stake purchase|regulation 29|sast)\b"),
    ("Fundraising", "fundraise_words", r"\b(fund ?rais(e|ing)|qip|qualified institutions? placement|preferential (issue|allotment)|rights issue|ncds?|non-convertible debentures?|commercial paper|ipo|offer for sale|allotment of (equity|warrants|securities))\b"),
    ("Dividends and Corporate Actions", "corporate_action_words", r"\b(dividend|bonus issue|bonus shares|stock split|sub-?division|buy-?back|record date|book closure|face value)\b"),
    ("Insider and Promoter Transactions", "insider_words", r"\b(insider trading|promoters? (buy|sell|sold|bought|pledge|stake)|pledge|encumbrance|regulation 7|regulation 31|creation of pledge|release of pledge)\b"),
    ("Credit Ratings", "rating_words", r"\b(credit ratings?|rating (upgrade|downgrade|reaffirmed|assigned|action)|crisil|icra|care ratings|india ratings|brickwork|acuite|outlook (revised|stable|positive|negative))\b"),
    ("Management Changes", "management_words", r"\b(change in (directors?|kmp|management)|appoint(s|ed|ment)? (of )?(an? )?(new )?(ceo|cfo|md|managing director|chairman|director|company secretary|whole-?time director|kmp)|resign(s|ed|ation)|cessation|re-?appointment)\b"),
    ("Capex and Expansion", "capex_words", r"\b(capex|capital expenditure|new (plant|facility|factory|unit)|capacity (expansion|addition)|commission(s|ed|ing) (of )?(a |the )?(plant|unit|facility|capacity)|greenfield|brownfield|expansion)\b"),
    ("Legal and Regulatory", "legal_words", r"\b(sebi order|show cause|penalty|litigation|court|tribunal|nclt|nclat|arbitration|settlement order|adjudication|regulatory action|tax demand|gst demand|income tax (demand|search))\b"),
    ("Bulk and Block Deals", "deal_words", r"\b(bulk deals?|block deals?)\b"),
    ("Government and Policy", "policy_words", r"\b(ministry|cabinet|government of india|govt\.?|union budget|(trade|industrial|fiscal|tax|government) policy|pib|gazette notification|rbi (policy|circular|guidelines)|sebi (circular|consultation|board meeting)|gst council)\b"),
    ("Economy and Markets", "economy_words", r"\b(gdp|inflation|cpi|wpi|repo rate|monetary policy|iip|fii|fpi|dii|sensex|nifty|rupee|bond yields?|crude oil|trade deficit|current account|forex reserves)\b"),
)
_COMPILED = tuple((c, rid, re.compile(p, re.I)) for c, rid, p in RULES)
ROUTINE_RE = re.compile(r"\b(trading window|closure of trading window|newspaper (advertisement|publication)|analysts?/?institutional investor meet|investor meet|copy of newspaper|loss of share certificates?|duplicate share certificates?)\b", re.I)


def canonical(name):
    """A category label as the owner typed it -> the canonical label, or None when it is not one of the 14."""
    s = re.sub(r"\s+", " ", (name or "").strip())
    for c in CATEGORIES:
        if s.lower() == c.lower():
            return c
    return _ALIASES.get(s.lower())


def parse_list(value):
    """'Orders; Capex' / 'Orders, Capex' / 'Orders|Capex' -> (canonical list, unknown labels)."""
    out, unknown = [], []
    for part in re.split(r"[;,|\n]", value or ""):
        part = part.strip()
        if not part:
            continue
        c = canonical(part)
        if c is None:
            unknown.append(part)
        elif c not in out:
            out.append(c)
    return out, unknown


# Policy and economy rules describe headlines, not a company's own filing (a filing that mentions a ministry as its customer is not policy news).
HEADLINE_ONLY = ("Government and Policy", "Economy and Markets")


def suggest(stream, *texts):
    """-> list of {category, rule} in CATEGORIES order; the stream's fallback when no rule fires."""
    blob = " \n ".join(t for t in texts if t)
    fired = {}
    for c, rid, rx in _COMPILED:
        if stream == "corporate_announcements" and c in HEADLINE_ONLY:
            continue
        if c not in fired and rx.search(blob):
            fired[c] = rid
    out = [{"category": c, "rule": fired[c]} for c in CATEGORIES if c in fired]
    if not out:
        out = [{"category": FALLBACK[stream], "rule": "fallback"}]
    return out


def is_routine(*texts):
    """Routine filings (trading-window closures, newspaper adverts, investor-meet intimations): tagged so the owner can skip them."""
    return any(ROUTINE_RE.search(t or "") for t in texts)
