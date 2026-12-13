"""
news_admin.publication - the website-side check of a signed news publication, and the replay decision.

Called by the website build (update.yml in "accept" mode, market_data.yml in "carry-forward" mode) only when news_trust.json
exists in the repository; without it nothing about news runs (news_publisher_web/REPLAY_PROTECTION.md).

  canonical()          canonical JSON (keys sorted, no whitespace, UTF-8), byte-identical to the News Admin's JavaScript
  p256_verify()        ECDSA P-256 / SHA-256 verification in pure Python (public data only, so constant time is not needed)
  load_trust()         the pinned public key and the replay floor (news_trust.json, kept in Arnavdev11/stock)
  check_publication()  every structural, record, hash, key and signature check of one publication file
  decide()             accept / refuse / abort against the last accepted state, which the news token cannot write
                       mode "accept" (update.yml only) or "carry-forward" (market_data.yml: never accepts a new publication)
                       With no anchor, only the owner-named bootstrap publication (news_trust.json version 2) is accepted,
                       by exact SHA-256 digest and before its expiry; otherwise news fails closed (R1).

Standard library only. Nothing here opens a network connection: the caller passes in the files it fetched.

Command line (prototype):
  python -m news_admin.publication verify  --trust news_trust.json --file approved_news.json
  python -m news_admin.publication decide  --mode accept|carry-forward --trust news_trust.json [--candidate approved_news.json] \\
      --live-state news_state.json --live-state-status ok|absent|error \\
      --cache-state anchor.json --cache-state-status ok|absent|error \\
      [--live-snapshot news.json] [--display-approved true|false] --out _site/out [--now 2026-12-12T15:40:00+05:30]
  Exit codes: 0 decided (see the printed decision), 2 abort (do not deploy), 1 bad arguments.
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

from .schema import validate_public

FORMAT = "stocklens-news-publication"
VERSION = 1
AUDIENCE = "getstocklens.in"
TRUST_FORMAT = "stocklens-news-trust"
STATE_FORMAT = "stocklens-news-state"
MAX_BYTES = 4 * 1024 * 1024
MAX_ITEMS = 5000
MAX_FUTURE = dt.timedelta(minutes=10)
TOP_KEYS = {"format", "version", "payload", "payload_sha256", "signature", "public_key"}
PAYLOAD_KEYS = {"audience", "key_id", "sequence", "exported_at", "count", "items"}
TRUST_KEYS = {"format", "version", "audience", "key_id", "public_key", "minimum_sequence", "max_age_hours"}          # version 1
BOOTSTRAP_KEYS = {"bootstrap_payload_sha256", "bootstrap_expires_at"}                                             # version 2 adds these
MODES = ("accept", "carry-forward")
STATE_KEYS = {"format", "version", "key_id", "sequence", "payload_sha256", "accepted_at"}
KEY_ID_RE = re.compile(r"^k_[0-9a-f]{16}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
STAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+05:30$")
B64_RE = re.compile(r"^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$")
SPKI_PREFIX = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200")
MAX_SAFE = 2 ** 53 - 1
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


# ------------------------------------------------------------------------------------------------ canonical JSON
class NotCanonical(ValueError):
    pass


def _check_values(v):
    if v is None or isinstance(v, (str, bool)):
        return
    if isinstance(v, int):
        if not -MAX_SAFE <= v <= MAX_SAFE:
            raise NotCanonical("only safe integers are allowed")
        return
    if isinstance(v, list):
        for x in v:
            _check_values(x)
        return
    if isinstance(v, dict):
        for k, x in v.items():
            if not isinstance(k, str):
                raise NotCanonical("keys must be strings")
            _check_values(x)
        return
    raise NotCanonical("unsupported value")


def canonical(v):
    """-> str. The same text as NA.publication.canonical in the News Admin page."""
    _check_values(v)
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


def _no_duplicates(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise NotCanonical("duplicate key %r" % k)
        d[k] = v
    return d


def _refuse_float(s):
    raise NotCanonical("numbers must be integers")


def _refuse_constant(s):
    raise NotCanonical("NaN and Infinity are not allowed")


def strict_loads(text):
    return json.loads(text, object_pairs_hook=_no_duplicates, parse_float=_refuse_float, parse_constant=_refuse_constant)


# ------------------------------------------------------------------------------------------------ ECDSA P-256 (verification only)
_P = 0xffffffff00000001000000000000000000000000ffffffffffffffffffffffff
_A = _P - 3
_B = 0x5ac635d8aa3a93e7b3ebbd55769886bc651d06b0cc53b0f63bce3c3e27d2604b
_N = 0xffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551
_G = (0x6b17d1f2e12c4247f8bce6e563a440f277037d812deb33a0f4a13945d898c296,
      0x4fe342e2fe1a7f9b8ee7eb4a7c0f9e162bce33576b315ececbb6406837bf51f5)


def _on_curve(pt):
    x, y = pt
    return 0 <= x < _P and 0 <= y < _P and (y * y - (x * x * x + _A * x + _B)) % _P == 0


# Jacobian coordinates (X, Y, Z); None is the point at infinity
def _jdouble(p):
    if p is None:
        return None
    x, y, z = p
    if y == 0:
        return None
    ysq = y * y % _P
    s = 4 * x * ysq % _P
    zsq = z * z % _P
    m = 3 * (x - zsq) * (x + zsq) % _P            # a = -3
    nx = (m * m - 2 * s) % _P
    ny = (m * (s - nx) - 8 * ysq * ysq) % _P
    nz = 2 * y * z % _P
    return (nx, ny, nz)


def _jadd(p, q):
    if p is None:
        return q
    if q is None:
        return p
    x1, y1, z1 = p
    x2, y2, z2 = q
    z1s, z2s = z1 * z1 % _P, z2 * z2 % _P
    u1, u2 = x1 * z2s % _P, x2 * z1s % _P
    s1, s2 = y1 * z2s * z2 % _P, y2 * z1s * z1 % _P
    if u1 == u2:
        return _jdouble(p) if s1 == s2 else None
    h, r = (u2 - u1) % _P, (s2 - s1) % _P
    h2 = h * h % _P
    h3 = h * h2 % _P
    u1h2 = u1 * h2 % _P
    nx = (r * r - h3 - 2 * u1h2) % _P
    ny = (r * (u1h2 - nx) - s1 * h3) % _P
    nz = h * z1 * z2 % _P
    return (nx, ny, nz)


def _affine_x(p):
    if p is None:
        return None
    x, _, z = p
    zi = pow(z, -1, _P)
    return x * zi * zi % _P


def _double_mul(u1, u2, q):
    """u1*G + u2*Q (Shamir's trick)"""
    g, qq = (_G[0], _G[1], 1), (q[0], q[1], 1)
    gq = _jadd(g, qq)
    acc = None
    for i in range(max(u1.bit_length(), u2.bit_length()) - 1, -1, -1):
        acc = _jdouble(acc)
        b1, b2 = (u1 >> i) & 1, (u2 >> i) & 1
        if b1 and b2:
            acc = _jadd(acc, gq)
        elif b1:
            acc = _jadd(acc, g)
        elif b2:
            acc = _jadd(acc, qq)
    return acc


def parse_spki(spki):
    """DER SubjectPublicKeyInfo of an uncompressed P-256 key -> (x, y), or ValueError"""
    if len(spki) != 91 or spki[:26] != SPKI_PREFIX or spki[26] != 4:
        raise ValueError("not an uncompressed P-256 public key")
    pt = (int.from_bytes(spki[27:59], "big"), int.from_bytes(spki[59:91], "big"))
    if not _on_curve(pt):
        raise ValueError("the public key is not on the P-256 curve")
    return pt


def p256_verify(public_point, message, signature):
    """signature: 64 bytes r||s (IEEE P1363, as WebCrypto produces). -> bool"""
    if len(signature) != 64:
        return False
    r, s = int.from_bytes(signature[:32], "big"), int.from_bytes(signature[32:], "big")
    if not (1 <= r < _N and 1 <= s < _N):
        return False
    e = int.from_bytes(hashlib.sha256(message).digest(), "big")
    w = pow(s, -1, _N)
    x = _affine_x(_double_mul(e * w % _N, r * w % _N, public_point))
    return x is not None and x % _N == r


# ------------------------------------------------------------------------------------------------ helpers
def _b64(s):
    if not isinstance(s, str) or not B64_RE.match(s):
        raise ValueError("not base64")
    try:
        return base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("not base64")


def key_id_of(spki):
    return "k_" + hashlib.sha256(spki).hexdigest()[:16]


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def parse_stamp(s):
    if not isinstance(s, str) or not STAMP_RE.match(s):
        return None
    try:
        return dt.datetime.fromisoformat(s)
    except ValueError:
        return None


def stamp(t):
    return t.astimezone(IST).replace(microsecond=0).isoformat()


# ------------------------------------------------------------------------------------------------ trust file and anchors
def load_trust(text):
    """news_trust.json text -> dict with 'point' added. Raises ValueError with a reason."""
    try:
        t = strict_loads(text)
    except (ValueError, NotCanonical) as e:
        raise ValueError("trust file: not valid JSON (%s)" % e)
    if not isinstance(t, dict) or "version" not in t or not _is_int(t["version"]) or t["version"] not in (1, 2):
        raise ValueError("trust file: version must be 1 or 2")
    keys = TRUST_KEYS if t["version"] == 1 else TRUST_KEYS | BOOTSTRAP_KEYS
    if set(t) != keys:
        raise ValueError("trust file: the fields of version %d must be exactly %s" % (t["version"], sorted(keys)))
    if t["format"] != TRUST_FORMAT or t["audience"] != AUDIENCE:
        raise ValueError("trust file: wrong format or audience")
    bootstrap = None
    if t["version"] == 2:
        bsha, bexp = t["bootstrap_payload_sha256"], t["bootstrap_expires_at"]
        if (bsha is None) != (bexp is None):
            raise ValueError("trust file: bootstrap_payload_sha256 and bootstrap_expires_at must both be set or both be null")
        if bsha is not None:
            if not (isinstance(bsha, str) and SHA_RE.match(bsha)):
                raise ValueError("trust file: bootstrap_payload_sha256 must be 64 lowercase hex characters")
            expires = parse_stamp(bexp)
            if expires is None:
                raise ValueError("trust file: bootstrap_expires_at must be YYYY-MM-DDTHH:MM:SS+05:30")
            bootstrap = (bsha, expires)
    if not (_is_int(t["minimum_sequence"]) and 0 <= t["minimum_sequence"] <= MAX_SAFE):
        raise ValueError("trust file: minimum_sequence must be a non-negative integer")
    if not (_is_int(t["max_age_hours"]) and 1 <= t["max_age_hours"] <= 24 * 30):
        raise ValueError("trust file: max_age_hours must be between 1 and 720")
    spki = _b64(t["public_key"])
    t = dict(t, point=parse_spki(spki), bootstrap=bootstrap)
    if key_id_of(spki) != t["key_id"]:
        raise ValueError("trust file: key_id does not match public_key")
    return t


def parse_state(text):
    """news_state.json text -> dict, or ValueError"""
    try:
        s = strict_loads(text)
    except (ValueError, NotCanonical) as e:
        raise ValueError("state: not valid JSON (%s)" % e)
    if not isinstance(s, dict) or set(s) != STATE_KEYS or s["format"] != STATE_FORMAT or s["version"] != 1:
        raise ValueError("state: wrong fields or format")
    if not (_is_int(s["sequence"]) and 1 <= s["sequence"] <= MAX_SAFE):
        raise ValueError("state: sequence not valid")
    if not (isinstance(s["payload_sha256"], str) and SHA_RE.match(s["payload_sha256"])):
        raise ValueError("state: payload_sha256 not valid")
    if not (isinstance(s["key_id"], str) and KEY_ID_RE.match(s["key_id"])) or parse_stamp(s["accepted_at"]) is None:
        raise ValueError("state: key_id or accepted_at not valid")
    return s


def state_text(doc, now):
    p = doc["payload"]
    return canonical({"format": STATE_FORMAT, "version": 1, "key_id": p["key_id"], "sequence": p["sequence"],
                      "payload_sha256": doc["payload_sha256"], "accepted_at": stamp(now)}) + "\n"


# ------------------------------------------------------------------------------------------------ one publication
def check_publication(data, trust):
    """bytes or str -> (doc or None, problems). doc is returned only when every check passes."""
    if isinstance(data, (bytes, bytearray)):
        if len(data) > MAX_BYTES:
            return None, ["too_large: over %d bytes" % MAX_BYTES]
        try:
            text = bytes(data).decode("utf-8")
        except UnicodeDecodeError:
            return None, ["not_text: not UTF-8"]
    else:
        text = data
        if len(text.encode("utf-8", "surrogatepass")) > MAX_BYTES:
            return None, ["too_large: over %d bytes" % MAX_BYTES]
    try:
        doc = strict_loads(text)
    except NotCanonical as e:
        return None, ["not_canonical: %s" % e]
    except ValueError:
        return None, ["not_json: the file is not valid JSON"]
    if not isinstance(doc, dict) or set(doc) != TOP_KEYS:
        return None, ["envelope: the top-level fields must be exactly %s" % ", ".join(sorted(TOP_KEYS))]
    p = []
    if doc["format"] != FORMAT:
        p.append("format: not a StockLens news publication")
    if doc["version"] != VERSION or not _is_int(doc["version"]):
        p.append("version: unsupported")
    if not (isinstance(doc["payload_sha256"], str) and SHA_RE.match(doc["payload_sha256"])):
        p.append("payload_sha256: not a SHA-256 hex digest")
    pl = doc["payload"]
    if not isinstance(pl, dict) or set(pl) != PAYLOAD_KEYS:
        return None, p + ["payload: the fields must be exactly %s" % ", ".join(sorted(PAYLOAD_KEYS))]
    if pl["audience"] != AUDIENCE:
        p.append("audience: this publication is not for %s" % AUDIENCE)
    if not (isinstance(pl["key_id"], str) and KEY_ID_RE.match(pl["key_id"])):
        p.append("key_id: not valid")
    if not (_is_int(pl["sequence"]) and 1 <= pl["sequence"] <= MAX_SAFE):
        p.append("sequence: must be a positive integer")
    if parse_stamp(pl["exported_at"]) is None:
        p.append("exported_at: not an IST timestamp")
    items = pl["items"]
    if not isinstance(items, list):
        return None, p + ["items: must be a list"]
    if len(items) > MAX_ITEMS:
        p.append("items: more than %d" % MAX_ITEMS)
    if not (_is_int(pl["count"]) and pl["count"] == len(items)):
        p.append("count: does not match the number of items")
    seen = set()
    for i, rec in enumerate(items[:MAX_ITEMS + 1]):
        bad = validate_public(rec)
        if not bad and any(isinstance(x, bool) for x in rec.values()):
            bad = ["no public field may be true or false"]
        if bad:
            p.append("item %d: %s" % (i + 1, "; ".join(bad)))
        elif rec["id"] in seen:
            p.append("item %d: repeated id %s" % (i + 1, rec["id"]))
        else:
            seen.add(rec["id"])
        if len(p) >= 20:
            break
    if p:
        return None, p
    try:
        if canonical(doc) != text:
            return None, ["not_canonical: the file is not in the exact signed form (edited, re-formatted or holds duplicate keys)"]
    except NotCanonical as e:
        return None, ["not_canonical: %s" % e]
    if pl["key_id"] != trust["key_id"] or doc["public_key"] != trust["public_key"]:
        return None, ["key: not signed by the trusted key %s" % trust["key_id"]]
    body = canonical(pl).encode("utf-8")
    if hashlib.sha256(body).hexdigest() != doc["payload_sha256"]:
        return None, ["payload_sha256: the items were changed after signing"]
    try:
        sig = _b64(doc["signature"])
    except ValueError:
        return None, ["signature: not base64"]
    if not p256_verify(trust["point"], body, sig):
        return None, ["signature: not valid for this content and the trusted key"]
    return doc, []


# ------------------------------------------------------------------------------------------------ the decision
OK, ABSENT, ERROR = "ok", "absent", "error"


def decide(trust_text, candidate, live_state=(ABSENT, None), cache_state=(ABSENT, None), live_snapshot=None, now=None, display_approved=False,
           mode="accept"):
    """
    trust_text: news_trust.json text from Arnavdev11/stock, or None (news not set up)
    candidate: bytes of news/approved_news.json from stocklens-news, or None (missing)
    live_state, cache_state: (status, text) with status "ok" | "absent" | "error"
    live_snapshot: bytes of https://getstocklens.in/out/news.json, or None
    -> dict {action, accepted, news (str|None), state (str|None), new_anchor (bool), reasons [..]}
       action: "skip" (no trust file), "abort" (deploy must not run), "accept" (candidate), "keep" (live snapshot kept),
               "none" (no news deployed; the anchor is carried forward)
    """
    if mode not in MODES:
        raise ValueError("mode must be one of %s" % ", ".join(MODES))
    now = now or dt.datetime.now(IST)
    reasons = []
    out = {"action": "none", "accepted": None, "news": None, "state": None, "new_anchor": False, "reasons": reasons}
    if trust_text is None:
        out["action"] = "skip"
        reasons.append("no news_trust.json: news is not set up; nothing about news is deployed")
        return out
    trust = load_trust(trust_text)
    # 1. the effective anchor
    anchors, statuses = [], []
    for name, (status, text) in (("live", live_state), ("cache", cache_state)):
        if status == OK:
            try:
                anchors.append((name, parse_state(text)))
                statuses.append(OK)
            except ValueError as e:
                statuses.append(ERROR)
                reasons.append("%s anchor unreadable: %s" % (name, e))
        elif status == ABSENT:
            statuses.append(ABSENT)
        else:
            statuses.append(ERROR)
            reasons.append("%s anchor could not be fetched" % name)
    if not anchors and ERROR in statuses:
        out["action"] = "abort"
        reasons.append("the last accepted publication cannot be determined: the deploy must not run (the live site is left unchanged)")
        return out
    anchor = None
    if anchors:
        anchors.sort(key=lambda a: a[1]["sequence"], reverse=True)
        anchor = anchors[0][1]
        if len(anchors) == 2 and anchors[0][1]["sequence"] == anchors[1][1]["sequence"] and anchors[0][1]["payload_sha256"] != anchors[1][1]["payload_sha256"]:
            reasons.append("the live and cache anchors disagree at sequence %d: nothing new is accepted" % anchor["sequence"])
            anchor = dict(anchor, conflict=True)
        reasons.append("last accepted publication: %d (from the %s anchor)" % (anchor["sequence"], anchors[0][0]))
    else:
        reasons.append("no anchor: only the owner-named bootstrap publication in news_trust.json can be accepted"
                       + (" (none is set)" if trust["bootstrap"] is None else ""))
    out["state"] = (canonical({k: anchor[k] for k in STATE_KEYS}) + "\n") if anchor else None
    # 2. the candidate
    if mode == "carry-forward":
        doc, problems = None, ["carry-forward mode: a new publication is accepted only by update.yml"]
    elif candidate is None:
        doc, problems = None, ["candidate missing"]
    else:
        doc, problems = check_publication(candidate, trust)
    if doc is not None:
        pl = doc["payload"]
        seq, sha, exported = pl["sequence"], doc["payload_sha256"], parse_stamp(pl["exported_at"])
        fresh = exported <= now + MAX_FUTURE and now - exported <= dt.timedelta(hours=trust["max_age_hours"])
        if anchor is not None and anchor.get("conflict"):
            problems = ["anchors conflict"] if not (seq == anchor["sequence"] and sha == anchor["payload_sha256"]) else []
        elif anchor is not None and seq == anchor["sequence"]:
            problems = [] if sha == anchor["payload_sha256"] else ["conflict: a different publication with the accepted sequence %d" % seq]
        elif anchor is not None and seq < anchor["sequence"]:
            problems = ["replay: sequence %d is older than the accepted %d" % (seq, anchor["sequence"])]
        elif seq < trust["minimum_sequence"]:
            problems = ["replay: sequence %d is below the trusted minimum %d" % (seq, trust["minimum_sequence"])]
        elif anchor is None:
            # R1: with no anchor, nothing is accepted automatically. Only the exact publication the owner named in news_trust.json
            # (SHA-256 of its canonical payload, recomputed here from the verified content) and only before the named expiry.
            digest = hashlib.sha256(canonical(pl).encode("utf-8")).hexdigest()
            b = trust["bootstrap"]
            if b is None:
                problems = ["no anchor and no owner-named bootstrap publication: news fails closed"]
            elif now >= b[1]:
                problems = ["bootstrap expired at %s: news fails closed" % stamp(b[1])]
            elif digest != b[0]:
                problems = ["not the owner-named bootstrap publication (digest %s...)" % digest[:12]]
            else:
                problems = []
        elif not fresh:
            problems = ["stale: exported %s, outside %d hours (or in the future)" % (pl["exported_at"], trust["max_age_hours"])]
    if doc is not None and not problems:
        out.update(action="accept", accepted=doc["payload"]["sequence"])
        new = anchor is None or doc["payload"]["sequence"] != anchor["sequence"]
        if new:
            out["state"] = state_text(doc, now)
            out["new_anchor"] = True
        reasons.append("accepted publication %d (%s)" % (doc["payload"]["sequence"], "new" if new else "unchanged"))
        news_text = candidate.decode("utf-8") if isinstance(candidate, (bytes, bytearray)) else candidate
    else:
        reasons.append("candidate refused: %s" % "; ".join(problems[:3]))
        news_text = None
        if anchor is not None and live_snapshot is not None:
            live, lp = check_publication(live_snapshot, trust)
            if live is not None and live["payload"]["sequence"] == anchor["sequence"] and live["payload_sha256"] == anchor["payload_sha256"]:
                out.update(action="keep", accepted=anchor["sequence"])
                news_text = live_snapshot.decode("utf-8") if isinstance(live_snapshot, (bytes, bytearray)) else live_snapshot
                reasons.append("kept the live publication %d" % anchor["sequence"])
            else:
                reasons.append("live snapshot not usable: %s" % ("; ".join(lp[:2]) if lp else "does not match the anchor"))
    if news_text is not None:
        if display_approved:
            out["news"] = news_text
        else:
            reasons.append("display gate closed: out/news.json is not deployed")
    return out


# ------------------------------------------------------------------------------------------------ command line
def _read(path, binary=False):
    with open(path, "rb" if binary else "r", **({} if binary else {"encoding": "utf-8"})) as f:
        return f.read()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m news_admin.publication", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--trust", required=True)
    v.add_argument("--file", required=True)
    d = sub.add_parser("decide")
    d.add_argument("--trust")
    d.add_argument("--candidate")
    for name in ("live-state", "cache-state"):
        d.add_argument("--" + name)
        d.add_argument("--" + name + "-status", choices=[OK, ABSENT, ERROR], default=ABSENT)
    d.add_argument("--live-snapshot")
    d.add_argument("--display-approved", choices=["true", "false"], default="false")
    d.add_argument("--out", required=True)
    d.add_argument("--now")
    d.add_argument("--mode", choices=MODES, default="accept")
    a = ap.parse_args(argv)
    if a.cmd == "verify":
        doc, problems = check_publication(_read(a.file, True), load_trust(_read(a.trust)))
        print(json.dumps({"valid": doc is not None, "problems": problems, "sequence": doc and doc["payload"]["sequence"]}))
        return 0 if doc is not None else 3
    if a.cmd == "decide" and a.mode == "carry-forward" and a.candidate:
        ap.error("--candidate is not allowed in carry-forward mode: only update.yml accepts a new publication")
    now = parse_stamp(a.now) if a.now else None
    if a.now and now is None:
        ap.error("--now must be YYYY-MM-DDTHH:MM:SS+05:30")

    def st(path, status):
        if status != OK:
            return (status, None)
        try:
            return (OK, _read(path))
        except (OSError, TypeError, UnicodeDecodeError):
            return (ERROR, None)
    res = decide(_read(a.trust) if a.trust and os.path.exists(a.trust) else None,
                 _read(a.candidate, True) if a.candidate and os.path.exists(a.candidate) else None,
                 st(a.live_state, a.live_state_status), st(a.cache_state, a.cache_state_status),
                 _read(a.live_snapshot, True) if a.live_snapshot and os.path.exists(a.live_snapshot) else None,
                 now, a.display_approved == "true", a.mode)
    if res["action"] != "abort":
        os.makedirs(a.out, exist_ok=True)
        for name, key in (("news_state.json", "state"), ("news.json", "news")):
            target = os.path.join(a.out, name)
            if res[key] is not None:
                with open(target, "w", encoding="utf-8", newline="") as f:
                    f.write(res[key])
            elif os.path.exists(target):
                os.remove(target)
    print(json.dumps(dict({k: res[k] for k in ("action", "accepted", "new_anchor", "reasons")}, mode=a.mode), indent=1))
    return 2 if res["action"] == "abort" else 0


if __name__ == "__main__":
    sys.exit(main())
