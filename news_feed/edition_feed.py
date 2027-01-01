"""
news_feed.edition_feed - the website-side check of the PUBLIC Phase 1 news feed (editions signed by the offline News Admin),
the replay decision, and the conversion into the website's display file out/news_editions.json.

How signed editions reach getstocklens.in (news_feed/README.md):
  News Admin (offline) signs -> Sender -> Phase 1 Worker verifies + atomic ledger -> static feed on <project>.pages.dev
  -> THIS step, at website build time: fetch the feed (news_feed/ci/feed_step.sh), verify EVERY edition again against a
     public key pinned separately in this repository (news_feed_trust.json), enforce replay/sequence rules against the last
     verified snapshot, and write a same-origin display file. The browser reads only that file; it never contacts the feed.

Fail-closed rules: nothing is shown unless the trust file exists AND the display gate NEWS_PUBLIC_DISPLAY_APPROVED is exactly
"true". If the new feed fails ANY check, the last verified snapshot (re-verified now) is carried forward; if there is none, no
news file is written. Nothing unsigned ever reaches the page: every displayed word is the signed text, byte for byte.

Standard library only (plus the website's own audited verifier in news_admin.publication). No network access here: the caller
passes in the files it fetched.

Command line:
  python -m news_feed.edition_feed paths  --index FEED_DIR/v1/feed.json              # the edition paths to fetch (checked)
  python -m news_feed.edition_feed decide --trust news_feed_trust.json --feed-dir FEED_DIR \\
      [--previous news_editions.json] --previous-status ok|absent|error --display-approved true|false --out _site/out [--now ISO]
  Exit codes: 0 decided (see the printed JSON), 1 bad arguments. A refused feed is a decision, not an error.
"""
import argparse
import base64
import binascii
import datetime as dt
import hashlib
import json
import os
import re
import sys

from news_admin.publication import IST, MAX_SAFE, NotCanonical, canonical, key_id_of, p256_verify, parse_spki, stamp, strict_loads

EDITION_FORMAT = "stocklens-news-edition"
FEED_FORMAT = "stocklens-news-feed"
TRUST_FORMAT = "stocklens-news-feed-trust"
DISPLAY_FORMAT = "stocklens-news-editions-display"
DISPLAY_FILE = "news_editions.json"
VERSION = 1
AUDIENCE = "getstocklens.in"
WINDOW_DAYS = 30
MAX_EDITION_BYTES = 64 * 1024
MAX_FEED_BYTES = 256 * 1024
MAX_DISPLAY_BYTES = 4 * 1024 * 1024
MAX_ITEMS = 200
MAX_TEXT = 1000
MAX_FUTURE = dt.timedelta(minutes=10)
MAX_DAYS_AHEAD = 1
MAX_KEYS = 4
# Admin category key -> the website's existing section key.
# The 14 detailed Admin categories remain unchanged in the encrypted vault and signed record.
# Categories without a dedicated website section are deliberately grouped under "other".
# Legacy Phase 1 keys remain accepted for already-signed editions.
SECTION_OF = {
    "financial-results": "other",
    "orders-and-contracts": "order-wins",
    "acquisitions-and-mergers": "other",  # classified from signed text by section_for()
    "fundraising": "fundraising",
    "dividends-and-corporate-actions": "other",
    "insider-and-promoter-transactions": "insider-trading",
    "credit-ratings": "credit-ratings",
    "management-changes": "management-changes",
    "capex-and-expansion": "expansion-capex",
    "legal-and-regulatory": "other",
    "bulk-and-block-deals": "other",  # classified from signed text by section_for()
    "government-and-policy": "other",
    "economy-and-markets": "other",
    "other-material-announcements": "other",
    # Existing Phase 1 signed keys (backward compatibility).
    "order-wins": "order-wins",
    "acquisitions": "acquisitions",
    "mergers-jvs": "mergers",
}
ACQUISITION_WORDS = re.compile(r"\\b(acquisition|acquire[sd]?|acquiring|takeover|takes over|buyout)\\b", re.I)
MERGER_WORDS = re.compile(r"\\b(merger|merge[sd]?|amalgamat\\w*|demerger)\\b", re.I)
BULK_WORDS = re.compile(r"\\bbulk deals?\\b", re.I)
BLOCK_WORDS = re.compile(r"\\bblock deals?\\b", re.I)


def section_for(category, text):
    """Map a detailed Admin category to one existing website section without guessing ambiguous cases."""
    section = SECTION_OF[category]
    text = text if isinstance(text, str) else ""
    if category == "acquisitions-and-mergers":
        acquisition = bool(ACQUISITION_WORDS.search(text))
        merger = bool(MERGER_WORDS.search(text))
        if acquisition != merger:
            return "acquisitions" if acquisition else "mergers"
        return "other"
    if category == "bulk-and-block-deals":
        bulk = bool(BULK_WORDS.search(text))
        block = bool(BLOCK_WORDS.search(text))
        if bulk != block:
            return "bulk-deals" if bulk else "block-deals"
        return "other"
    return section

TOP_KEYS = {"format", "payload", "payload_sha256", "signature", "version"}
PAYLOAD_KEYS = {"action", "audience", "document_sha256", "edition_date", "items", "key_id", "sequence", "signed_at"}
ITEM_KEYS = {"category", "position", "text"}
FEED_KEYS = {"as_of", "audience", "editions", "feed_version", "format", "generated_at", "last_sequence", "version", "window_days"}
ENTRY_KEYS = {"edition_date", "path", "payload_sha256", "sequence"}
TRUST_KEYS = {"format", "version", "audience", "feed_url", "keys", "min_sequence", "min_feed_version"}
DISPLAY_KEYS = {"format", "version", "audience", "as_of", "generated_at", "feed_version", "last_sequence", "editions"}
DISPLAY_EDITION_KEYS = {"edition_date", "sequence", "payload_sha256", "key_id", "signed_at", "items", "signed_edition"}
DISPLAY_ITEM_KEYS = {"section", "position", "text"}

KEY_ID_RE = re.compile(r"^k_[0-9a-f]{16}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+05:30$")
SIG_RE = re.compile(r"^[A-Za-z0-9+/]{86}==$")
SPKI_B64_RE = re.compile(r"^[A-Za-z0-9+/]{122}==$")
FEED_URL_RE = re.compile(r"^https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*(?::\d{1,5})?$")
# the same refusals as Phase 1 textProblems(): C0/C1 controls, line/paragraph separators, bidi embeddings/overrides/isolates, BOM
FORBIDDEN_RE = re.compile("[\u0000-\u001f\u007f-\u009f\u2028\u2029\u202a-\u202e\u2066-\u2069\ufeff]")
SURROGATE_RE = re.compile("[\ud800-\udfff]")      # in a Python str every surrogate code point is unpaired
JS_SPACE = "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"


class Refused(ValueError):
    """a check failed; the message is safe to print (never news text)"""


# ------------------------------------------------------------------------------------------------ small helpers
def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _date(s):
    if not isinstance(s, str) or not DATE_RE.match(s):
        return None
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return None


def _stamp(s):
    if not isinstance(s, str) or not STAMP_RE.match(s):
        return None
    try:
        return dt.datetime.fromisoformat(s)
    except ValueError:
        return None


def _b64(s):
    try:
        return base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise Refused("not base64")


def _strict_canonical(text, what):
    """text -> object; the text must be exactly the canonical JSON of the object (as Phase 1 requires)"""
    try:
        obj = strict_loads(text)
        canon = canonical(obj)
    except (NotCanonical, ValueError) as e:
        raise Refused("%s: not canonical JSON (%s)" % (what, str(e)[:60]))
    if canon != text:
        raise Refused("%s: not exactly the canonical signed text" % what)
    return obj


def text_problems(t):
    """Phase 1 textProblems(), the same rules"""
    if not isinstance(t, str):
        return ["not text"]
    if not t:
        return ["empty"]
    p = []
    if FORBIDDEN_RE.search(t):
        p.append("contains a control, line-break, bidirectional-override or BOM character")
    if SURROGATE_RE.search(t):
        p.append("contains an invalid (unpaired) character")
    if t[0] in JS_SPACE or t[-1] in JS_SPACE:
        p.append("starts or ends with a space")
    if len(t) > MAX_TEXT:
        p.append("longer than %d characters" % MAX_TEXT)
    return p


def today_ist(now):
    return now.astimezone(IST).date()


def in_window(edition_date, now):
    d, t = _date(edition_date), today_ist(now)
    return d is not None and t - dt.timedelta(days=WINDOW_DAYS - 1) <= d <= t + dt.timedelta(days=MAX_DAYS_AHEAD)



# Signing keys that exist only for TESTING (the same list as tools/known-test-keys.mjs in Arnavdev11/stocklens-news). The production
# trust file (news_feed_trust.json) may never pin one: load_trust refuses it unless a TEST explicitly passes allow_test_keys=True
# (command line: --allow-test-keys, which news_feed/ci/feed_step.sh and the workflows never pass; test_news_feed.py checks that).
KNOWN_TEST_KEYS = {
    "k_ff67c915e6b1ec5a": "Windows isolated test kit (NewsAdmin-TEST-vault.vault / EXPECTED-trusted-keys.json)",
    "k_4454734b0af33266": "Windows isolated test kit: the deliberately wrong key",
    "k_b4d2335616e22447": "News Admin test fixture (previous-build vault)",
    "k_a9c01a956cfd0deb": "News Admin test fixture (web vault)",
    "k_b23562049910c864": "the Edge-test key of the earlier web News Admin (test vault)",
    "k_8dc556063a5a003e": "tests/fixtures/news_feed trust-test-key-A (throwaway)",
    "k_7171f8643f373959": "tests/fixtures/news_feed trust-test-key-B (throwaway)",
    "k_0000000000000000": "placeholder used in tests",
}
# ------------------------------------------------------------------------------------------------ trust file
def load_trust(text, allow_test_keys=False):
    """news_feed_trust.json text -> dict with 'points' {key_id: (x, y)}. Raises Refused. A known TEST key is refused unless allow_test_keys."""
    try:
        t = strict_loads(text)
    except (NotCanonical, ValueError):
        raise Refused("trust file: not valid JSON")
    if not isinstance(t, dict) or set(t) != TRUST_KEYS:
        raise Refused("trust file: must have exactly the fields " + ", ".join(sorted(TRUST_KEYS)))
    if t["format"] != TRUST_FORMAT or t["version"] != VERSION or t["audience"] != AUDIENCE:
        raise Refused("trust file: wrong format, version or audience")
    if not isinstance(t["feed_url"], str) or not FEED_URL_RE.match(t["feed_url"]):
        raise Refused("trust file: feed_url must be an https origin with no path, e.g. https://name.pages.dev")
    for k in ("min_sequence", "min_feed_version"):
        if not _is_int(t[k]) or not 0 <= t[k] <= MAX_SAFE:
            raise Refused("trust file: %s must be a whole number" % k)
    keys = t["keys"]
    if not isinstance(keys, list) or not 1 <= len(keys) <= MAX_KEYS:
        raise Refused("trust file: keys must list 1 to %d public keys" % MAX_KEYS)
    points = {}
    for k in keys:
        if not isinstance(k, dict) or set(k) != {"key_id", "public_key"} or not isinstance(k["key_id"], str) or not KEY_ID_RE.match(k["key_id"]):
            raise Refused("trust file: each key needs exactly key_id and public_key")
        if k["key_id"] in KNOWN_TEST_KEYS and not allow_test_keys:
            raise Refused("trust file: %s is a TEST key (%s); never trust it in production" % (k["key_id"], KNOWN_TEST_KEYS[k["key_id"]]))
        if not isinstance(k["public_key"], str) or not SPKI_B64_RE.match(k["public_key"]):
            raise Refused("trust file: public_key must be a base64 P-256 SPKI")
        spki = _b64(k["public_key"])
        if key_id_of(spki) != k["key_id"]:
            raise Refused("trust file: key_id %s does not match its public key" % k["key_id"])
        try:
            points[k["key_id"]] = parse_spki(spki)
        except ValueError as e:
            raise Refused("trust file: %s" % e)
    if len(points) != len(keys):
        raise Refused("trust file: duplicate key")
    return dict(t, points=points)


# ------------------------------------------------------------------------------------------------ one signed edition
def check_edition_text(text, trust):
    """exact edition file text -> envelope (a verified PUBLISHED edition). Raises Refused. No time-of-submission rules."""
    if not isinstance(text, str) or len(text.encode("utf-8", "surrogatepass")) > MAX_EDITION_BYTES:
        raise Refused("edition: missing or larger than %d bytes" % MAX_EDITION_BYTES)
    env = _strict_canonical(text, "edition")
    if not isinstance(env, dict) or set(env) != TOP_KEYS:
        raise Refused("edition: must have exactly the fields " + ", ".join(sorted(TOP_KEYS)))
    if env["format"] != EDITION_FORMAT or env["version"] != VERSION:
        raise Refused("edition: not a %s v%d" % (EDITION_FORMAT, VERSION))
    if not isinstance(env["payload_sha256"], str) or not SHA_RE.match(env["payload_sha256"]):
        raise Refused("edition: payload_sha256 malformed")
    if not isinstance(env["signature"], str) or not SIG_RE.match(env["signature"]):
        raise Refused("edition: signature malformed")
    pl = env["payload"]
    if not isinstance(pl, dict) or set(pl) != PAYLOAD_KEYS:
        raise Refused("edition: payload must have exactly the fields " + ", ".join(sorted(PAYLOAD_KEYS)))
    if pl["action"] != "publish":
        raise Refused("edition: only published editions belong in the feed")
    if pl["audience"] != AUDIENCE:
        raise Refused("edition: signed for another audience")
    if not isinstance(pl["key_id"], str) or not KEY_ID_RE.match(pl["key_id"]):
        raise Refused("edition: key_id malformed")
    if not _is_int(pl["sequence"]) or not 1 <= pl["sequence"] <= MAX_SAFE:
        raise Refused("edition: sequence must be a positive safe integer")
    if _stamp(pl["signed_at"]) is None or _date(pl["edition_date"]) is None:
        raise Refused("edition: signed_at or edition_date malformed")
    if not isinstance(pl["document_sha256"], str) or not SHA_RE.match(pl["document_sha256"]):
        raise Refused("edition: document_sha256 malformed")
    items = pl["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise Refused("edition: 1 to %d items" % MAX_ITEMS)
    for i, it in enumerate(items):
        if not isinstance(it, dict) or set(it) != ITEM_KEYS or it["position"] != i + 1 or not _is_int(it["position"]) or it["category"] not in SECTION_OF:
            raise Refused("edition: item %d malformed (fields, position or category)" % (i + 1))
        tp = text_problems(it["text"])
        if tp:
            raise Refused("edition: item %d text %s" % (i + 1, tp[0]))
    payload_bytes = canonical(pl).encode("utf-8")
    if hashlib.sha256(payload_bytes).hexdigest() != env["payload_sha256"]:
        raise Refused("edition: payload_sha256 does not match the payload")
    point = trust["points"].get(pl["key_id"])
    if point is None:
        raise Refused("edition: key %s is not pinned on the website" % pl["key_id"])
    if not p256_verify(point, payload_bytes, _b64(env["signature"])):
        raise Refused("edition: the signature does not verify")
    return env


# ------------------------------------------------------------------------------------------------ the feed index
def check_index_text(text):
    """v1/feed.json text -> index dict (shape only). Raises Refused."""
    if not isinstance(text, str) or len(text.encode("utf-8", "surrogatepass")) > MAX_FEED_BYTES:
        raise Refused("feed: missing or larger than %d bytes" % MAX_FEED_BYTES)
    try:
        f = strict_loads(text)
    except (NotCanonical, ValueError):
        raise Refused("feed: not valid JSON")
    if not isinstance(f, dict) or set(f) != FEED_KEYS or f["format"] != FEED_FORMAT or f["version"] != VERSION or f["audience"] != AUDIENCE:
        raise Refused("feed: not a %s v%d for %s" % (FEED_FORMAT, VERSION, AUDIENCE))
    if f["window_days"] != WINDOW_DAYS or _date(f["as_of"]) is None or _stamp(f["generated_at"]) is None:
        raise Refused("feed: window, as_of or generated_at malformed")
    for k in ("last_sequence", "feed_version"):
        if not _is_int(f[k]) or not 0 <= f[k] <= MAX_SAFE:
            raise Refused("feed: %s must be a safe whole number" % k)
    if not isinstance(f["editions"], list) or len(f["editions"]) > WINDOW_DAYS + MAX_DAYS_AHEAD:
        raise Refused("feed: editions must be a list of at most %d entries" % (WINDOW_DAYS + MAX_DAYS_AHEAD))
    seen, prev_date = set(), None
    for i, e in enumerate(f["editions"]):
        if not isinstance(e, dict) or set(e) != ENTRY_KEYS or _date(e["edition_date"]) is None or not isinstance(e["payload_sha256"], str) \
                or not SHA_RE.match(e["payload_sha256"]) or not _is_int(e["sequence"]) or not 1 <= e["sequence"] <= f["last_sequence"]:
            raise Refused("feed: entry %d malformed" % (i + 1))
        if e["path"] != "v1/editions/" + e["payload_sha256"] + ".json":
            raise Refused("feed: entry %d has an unexpected path" % (i + 1))
        if e["edition_date"] in seen or (prev_date is not None and e["edition_date"] > prev_date):
            raise Refused("feed: entries must be one per date, newest first")
        seen.add(e["edition_date"])
        prev_date = e["edition_date"]
    return f


def edition_paths(index_text):
    """the checked list of edition paths to fetch"""
    return [e["path"] for e in check_index_text(index_text)["editions"]]


def check_feed(feed_dir, trust, now):
    """FEED_DIR with v1/feed.json and the edition files -> display document (verified). Raises Refused."""
    try:
        with open(os.path.join(feed_dir, "v1", "feed.json"), "rb") as fh:
            raw = fh.read(MAX_FEED_BYTES + 1)
        idx_text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        raise Refused("feed: v1/feed.json missing or not UTF-8")
    f = check_index_text(idx_text)
    editions = []
    for e in f["editions"]:
        if _date(e["edition_date"]) > today_ist(now) + dt.timedelta(days=MAX_DAYS_AHEAD):
            raise Refused("feed: an edition is dated too far ahead (%s)" % e["edition_date"])
        if not in_window(e["edition_date"], now):
            continue                                                  # aged out of the 30-day window since the feed was written
        if e["sequence"] < trust["min_sequence"]:
            raise Refused("feed: %s is below the pinned minimum sequence" % e["edition_date"])
        try:
            with open(os.path.join(feed_dir, *e["path"].split("/")), "rb") as fh:
                raw = fh.read(MAX_EDITION_BYTES + 1)
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            raise Refused("feed: the edition file for %s is missing or not UTF-8" % e["edition_date"])
        env = check_edition_text(text, trust)
        pl = env["payload"]
        if env["payload_sha256"] != e["payload_sha256"] or pl["edition_date"] != e["edition_date"] or pl["sequence"] != e["sequence"]:
            raise Refused("feed: the edition file for %s does not match its feed entry" % e["edition_date"])
        if _stamp(pl["signed_at"]) > now + MAX_FUTURE:
            raise Refused("feed: %s was signed in the future" % e["edition_date"])
        editions.append(display_edition(env, text))
    if f["feed_version"] < trust["min_feed_version"]:
        raise Refused("feed: feed_version is below the pinned minimum")
    return {"format": DISPLAY_FORMAT, "version": VERSION, "audience": AUDIENCE, "as_of": f["as_of"], "generated_at": stamp(now),
            "feed_version": f["feed_version"], "last_sequence": f["last_sequence"], "editions": editions}


def display_edition(env, text):
    """a verified envelope -> its display entry (only signed values; the signed text kept so anyone can re-verify)"""
    pl = env["payload"]
    return {"edition_date": pl["edition_date"], "sequence": pl["sequence"], "payload_sha256": env["payload_sha256"], "key_id": pl["key_id"],
            "signed_at": pl["signed_at"], "signed_edition": text,
            "items": [{"section": section_for(it["category"], it["text"]), "position": it["position"], "text": it["text"]} for it in pl["items"]]}


# ------------------------------------------------------------------------------------------------ the previous snapshot
def check_display(text, trust, now):
    """a display document written by this module earlier -> the same document re-verified from its signed editions,
    with editions that left the window dropped. Raises Refused."""
    if not isinstance(text, str) or len(text.encode("utf-8", "surrogatepass")) > MAX_DISPLAY_BYTES:
        raise Refused("previous snapshot: missing or too large")
    try:
        d = strict_loads(text)
    except (NotCanonical, ValueError):
        raise Refused("previous snapshot: not valid JSON")
    if not isinstance(d, dict) or set(d) != DISPLAY_KEYS or d["format"] != DISPLAY_FORMAT or d["version"] != VERSION or d["audience"] != AUDIENCE:
        raise Refused("previous snapshot: not a %s v%d" % (DISPLAY_FORMAT, VERSION))
    for k in ("feed_version", "last_sequence"):
        if not _is_int(d[k]) or not 0 <= d[k] <= MAX_SAFE:
            raise Refused("previous snapshot: %s malformed" % k)
    if not isinstance(d["editions"], list) or len(d["editions"]) > WINDOW_DAYS + MAX_DAYS_AHEAD:
        raise Refused("previous snapshot: editions malformed")
    kept, dates = [], set()
    for e in d["editions"]:
        if not isinstance(e, dict) or set(e) != DISPLAY_EDITION_KEYS:
            raise Refused("previous snapshot: an edition entry is malformed")
        env = check_edition_text(e["signed_edition"], trust)
        derived = display_edition(env, e["signed_edition"])
        if derived != e or e["sequence"] > d["last_sequence"] or e["edition_date"] in dates:
            raise Refused("previous snapshot: an entry does not match its signed edition")
        dates.add(e["edition_date"])
        if in_window(e["edition_date"], now):
            kept.append(derived)
    return dict(d, editions=kept)


# ------------------------------------------------------------------------------------------------ replay / sequence rules
def replay_problems(new, prev, trust):
    """new verified display doc vs the previous verified one (or None) -> [] when the new feed may replace it"""
    p = []
    floor_v = max(trust["min_feed_version"], prev["feed_version"] if prev else 0)
    floor_s = max(trust["min_sequence"], prev["last_sequence"] if prev else 0)
    if new["feed_version"] < floor_v:
        p.append("replay: feed_version %d is older than %d" % (new["feed_version"], floor_v))
    if new["last_sequence"] < floor_s:
        p.append("replay: last_sequence went backwards")
    for e in new["editions"]:
        if e["sequence"] < trust["min_sequence"] or e["sequence"] > new["last_sequence"]:
            p.append("replay: %s has a sequence outside the feed's range" % e["edition_date"])
    if prev:
        old = {e["edition_date"]: e for e in prev["editions"]}
        for e in new["editions"]:
            o = old.get(e["edition_date"])
            if o and (e["sequence"] < o["sequence"] or (e["sequence"] == o["sequence"] and e["payload_sha256"] != o["payload_sha256"])):
                p.append("replay: %s went back to an older edition" % e["edition_date"])
        if new["feed_version"] == prev["feed_version"]:
            if {(e["edition_date"], e["payload_sha256"]) for e in new["editions"]} - {(e["edition_date"], e["payload_sha256"]) for e in prev["editions"]}:
                p.append("replay: same feed_version but different editions")
    return p


# ------------------------------------------------------------------------------------------------ the decision
def decide(trust_text, feed_dir, previous=(), display_approved=False, now=None, allow_test_keys=False):
    """previous: [(source name, status ok|absent|error, text)] - the last snapshot from the live site and from the build cache.
    -> {decision, display (doc or None), reasons}. decision: publish | carry-forward | none.
    The replay floor is the NEWEST previous snapshot that re-verifies. If a source could not be read (or does not verify) and no
    other source verifies, the floor is unknown: nothing new is accepted. Never raises for a bad feed: refusing is a decision."""
    now = now or dt.datetime.now(IST)
    reasons = []
    try:
        trust = load_trust(trust_text, allow_test_keys)
    except Refused as e:
        return {"decision": "none", "display": None, "reasons": [str(e)]}
    verified, unknown = [], False
    for name, status, text in previous:
        if status == "ok":
            try:
                verified.append(check_display(text, trust, now))
            except Refused as e:
                unknown = True
                reasons.append("%s: %s" % (name, e))
        elif status != "absent":
            unknown = True
            reasons.append("%s: the previous snapshot could not be read" % name)
    prev = max(verified, key=lambda d: (d["feed_version"], d["last_sequence"])) if verified else None
    prev_ok = prev is not None or not unknown
    try:
        new = check_feed(feed_dir, trust, now)
    except Refused as e:
        new = None
        reasons.append(str(e))
    if new is not None and not prev_ok:
        reasons.append("the new feed verifies, but without a readable previous snapshot it cannot be checked for replay")
        new = None
    if new is not None:
        rp = replay_problems(new, prev, trust)
        if rp:
            reasons.extend(rp)
            new = None
    if new is not None:
        out = {"decision": "publish", "display": new, "reasons": reasons}
    elif prev is not None:
        out = {"decision": "carry-forward", "display": dict(prev, generated_at=stamp(now)), "reasons": reasons}
    else:
        out = {"decision": "none", "display": None, "reasons": reasons}
    if not display_approved:
        out["reasons"].append("display gate closed (NEWS_PUBLIC_DISPLAY_APPROVED is not \"true\"): nothing is written")
    return out


def write_display(result, out_dir, display_approved):
    """write out/news_editions.json only when the gate is open and there is something verified; otherwise make sure no such
    file is left in the site folder. -> the path written or None"""
    path = os.path.join(out_dir, DISPLAY_FILE)
    if not display_approved or result["display"] is None:
        if os.path.lexists(path):
            os.remove(path)
        return None
    os.makedirs(out_dir, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(canonical(result["display"]))
    os.replace(tmp, path)
    return path


def summary(result):
    """a printable summary with no news text"""
    d = result["display"]
    return {"decision": result["decision"], "editions": len(d["editions"]) if d else 0,
            "dates": [e["edition_date"] for e in d["editions"]] if d else [], "feed_version": d["feed_version"] if d else None,
            "last_sequence": d["last_sequence"] if d else None, "reasons": result["reasons"]}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m news_feed.edition_feed")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pp = sub.add_parser("paths")
    pp.add_argument("--index", required=True)
    dp = sub.add_parser("decide")
    dp.add_argument("--trust", required=True)
    dp.add_argument("--feed-dir", required=True)
    dp.add_argument("--previous", help="the live site's last snapshot")
    dp.add_argument("--previous-status", choices=("ok", "absent", "error"), required=True)
    dp.add_argument("--cache", help="the build cache's last snapshot")
    dp.add_argument("--cache-status", choices=("ok", "absent", "error"), default="absent")
    dp.add_argument("--display-approved", choices=("true", "false"), required=True)
    dp.add_argument("--out", required=True)
    dp.add_argument("--now")
    dp.add_argument("--allow-test-keys", action="store_true", help="TESTS ONLY: accept a trust file that pins a known test key")
    a = ap.parse_args(argv)
    if a.cmd == "paths":
        try:
            with open(a.index, "rb") as fh:
                for p in edition_paths(fh.read(MAX_FEED_BYTES + 1).decode("utf-8")):
                    print(p)
        except (OSError, UnicodeDecodeError, Refused) as e:
            print("feed index refused: %s" % e, file=sys.stderr)
        return 0
    now = dt.datetime.fromisoformat(a.now) if a.now else None
    if now is not None and now.tzinfo is None:
        print("--now needs a time zone", file=sys.stderr)
        return 1
    try:
        with open(a.trust, encoding="utf-8") as fh:
            trust_text = fh.read()
    except OSError:
        trust_text = ""
    def source(name, status, p):
        if status != "ok":
            return (name, status, None)
        try:
            with open(p, encoding="utf-8") as fh:
                return (name, "ok", fh.read(MAX_DISPLAY_BYTES + 1))
        except (OSError, TypeError, UnicodeDecodeError):
            return (name, "error", None)
    approved = a.display_approved == "true"
    previous = [source("live site", a.previous_status, a.previous), source("build cache", a.cache_status, a.cache)]
    result = decide(trust_text, a.feed_dir, previous, approved, now, a.allow_test_keys)
    written = write_display(result, a.out, approved)
    print(json.dumps(dict(summary(result), written=bool(written)), ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
