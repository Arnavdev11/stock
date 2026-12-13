"""
news_admin/symbols.py - NSE symbol verification against the published stock directory (stock_directory.json, schema 1).

Rules (from the approved plan):
  * a symbol must match a directory entry exactly (after trimming and upper-casing) to count as Verified;
  * an ISIN is looked up the same way; a symbol and an ISIN that point at different companies is a conflict;
  * a company name alone never verifies: it yields at most 3 candidates for the owner to pick;
  * headlines may be "Market-wide" instead of naming a company.

The directory is read from a local path the caller gives (the owner's copy of stocklens-data/stock_directory.json). Nothing is fetched.
"""
import json
import re

ISIN_RE = re.compile(r"^IN[A-Z0-9]{9}[0-9]$")
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9&\-]{0,19}$")
MARKET_WIDE_WORDS = {"MARKET-WIDE", "MARKET WIDE", "MARKETWIDE", "MARKET", "-", "NA", "N/A", "NONE"}
MAX_CANDIDATES = 3
_NAME_NOISE = {"LTD", "LIMITED", "LT", "CO", "COMPANY", "CORP", "CORPN", "CORPORATION", "INC", "PVT", "PRIVATE", "THE", "AND", "OF", "INDIA", "IND"}
_ABBREV = {"SERV": "SERVICES", "SERVICE": "SERVICES", "INDS": "INDUSTRIES", "INDUS": "INDUSTRIES", "TECH": "TECHNOLOGIES",
           "TECHNOLOGY": "TECHNOLOGIES", "MGMT": "MANAGEMENT", "FIN": "FINANCE", "FINANCIAL": "FINANCE", "INTL": "INTERNATIONAL",
           "ENGG": "ENGINEERING", "PHARMA": "PHARMACEUTICALS", "CHEM": "CHEMICALS", "&": "AND"}


class DirectoryError(Exception):
    pass


def _name_tokens(name):
    s = re.sub(r"[^A-Z0-9& ]", " ", (name or "").upper().replace("&", " & "))
    out = []
    for t in s.split():
        t = _ABBREV.get(t, t)
        if t not in _NAME_NOISE and t != "AND":
            out.append(t)
    return out


def market_wide_word(value):
    return (value or "").strip().upper() in MARKET_WIDE_WORDS


class Directory:
    """The NSE stock directory, indexed by symbol and ISIN."""

    def __init__(self, entries, built_on=None):
        self.by_symbol, self.by_isin, self.built_on = {}, {}, built_on
        for e in entries:
            if not (isinstance(e, dict) and set(e) == {"symbol", "isin", "name"}):
                raise DirectoryError("each directory entry must hold exactly symbol, isin and name")
            sym, isin, name = e["symbol"], e["isin"], e["name"]
            if not (isinstance(sym, str) and SYMBOL_RE.match(sym)) or not (isinstance(isin, str) and ISIN_RE.match(isin)) or not (isinstance(name, str) and name.strip()):
                raise DirectoryError("unusable directory entry: %r" % (e,))
            if sym in self.by_symbol:
                raise DirectoryError("duplicate symbol in the directory: %s" % sym)
            entry = {"symbol": sym, "isin": isin, "name": name}
            self.by_symbol[sym] = entry
            self.by_isin.setdefault(isin, entry)
        if not self.by_symbol:
            raise DirectoryError("the stock directory is empty")
        self._tokens = {s: _name_tokens(e["name"]) for s, e in self.by_symbol.items()}

    @classmethod
    def from_doc(cls, doc):
        if not isinstance(doc, dict) or doc.get("schema_version") != 1 or doc.get("kind") != "stock_directory" or not isinstance(doc.get("symbols"), list):
            raise DirectoryError("not a stock_directory document (schema_version 1)")
        return cls(doc["symbols"], built_on=doc.get("built_on"))

    @classmethod
    def load(cls, path):
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError) as e:
            raise DirectoryError("cannot read the stock directory at %s: %s" % (path, e))
        return cls.from_doc(doc)

    def __len__(self):
        return len(self.by_symbol)

    def candidates(self, name, limit=MAX_CANDIDATES):
        """Up to `limit` entries whose name looks like `name`. Never a verification: the owner must pick one.
        Score = shared significant words, with a bonus for prefix matches (directory names are cut at 25 characters)."""
        want = _name_tokens(name)
        if not want:
            return []
        scored = []
        for sym, toks in self._tokens.items():
            if not toks:
                continue
            score = 0.0
            for w in want:
                if w in toks:
                    score += 1
                elif len(w) >= 4 and any(t.startswith(w) or (len(t) >= 4 and w.startswith(t)) for t in toks):
                    score += 0.6
            if score <= 0:
                continue
            share = score / max(len(want), 1)
            cover = score / max(len(toks), 1)
            if share < 0.5:
                continue
            scored.append((-(share + cover), sym))
        scored.sort()
        return [dict(self.by_symbol[s]) for _, s in scored[:limit]]

    def resolve(self, symbol="", isin="", name="", market_wide_allowed=False):
        """-> dict(status, company, candidates, problems).
        status: verified | market_wide | candidates | not_found | conflict | missing."""
        sym = (symbol or "").strip().upper()
        isin_v = (isin or "").strip().upper()
        res = {"status": "missing", "company": None, "candidates": [], "problems": []}
        if market_wide_word(sym) or (not sym and not isin_v and market_wide_word(name)):
            if market_wide_allowed:
                res["status"] = "market_wide"
                return res
            res["problems"].append("symbol_required: corporate announcements need a verified NSE symbol; market-wide is only for headlines")
            return res
        by_sym = self.by_symbol.get(sym) if sym else None
        by_isin = self.by_isin.get(isin_v) if isin_v else None
        if isin_v and not ISIN_RE.match(isin_v):
            res["problems"].append("isin_not_valid: %s" % isin_v)
        if sym and by_sym is None:
            res["problems"].append("symbol_not_in_directory: %s is not in the NSE stock directory" % sym)
        if isin_v and ISIN_RE.match(isin_v) and by_isin is None:
            res["problems"].append("isin_not_in_directory: %s" % isin_v)
        if by_sym and by_isin and by_sym["symbol"] != by_isin["symbol"]:
            res["status"] = "conflict"
            res["problems"].append("symbol_isin_conflict: %s is %s, but ISIN %s is %s" % (sym, by_sym["name"], isin_v, by_isin["symbol"]))
            return res
        hit = by_sym or by_isin
        if hit and not res["problems"]:
            res["status"], res["company"] = "verified", dict(hit)
            return res
        if hit and by_sym is None and sym:
            # symbol unknown but ISIN known: do not guess, offer the ISIN's company as a candidate
            res["candidates"] = [dict(hit)]
        if not res["candidates"] and name:
            res["candidates"] = self.candidates(name)
        if res["candidates"]:
            res["status"] = "candidates"
        elif sym or isin_v:
            res["status"] = "not_found"
        elif market_wide_allowed:
            res["status"] = "market_wide"
        else:
            res["problems"].append("symbol_required: corporate announcements need a verified NSE symbol")
        return res


class MissingDirectory:
    """Stands in until the owner loads stock_directory.json: nothing verifies, and every announcement says why."""
    built_on = None

    def __len__(self):
        return 0

    def candidates(self, name, limit=MAX_CANDIDATES):
        return []

    def resolve(self, symbol="", isin="", name="", market_wide_allowed=False):
        sym = (symbol or "").strip().upper()
        if market_wide_allowed and (market_wide_word(sym) or (not sym and not (isin or "").strip())):
            return {"status": "market_wide", "company": None, "candidates": [], "problems": []}
        return {"status": "not_found" if (sym or isin) else "missing", "company": None, "candidates": [],
                "problems": ["directory_not_loaded: load stock_directory.json in Settings to verify NSE symbols"]}
