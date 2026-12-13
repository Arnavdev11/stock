"""
news_admin/store.py - the private, encrypted item store.

The database is SQLite held in memory while the panel is unlocked. After every change it is serialised, encrypted (vault.seal) and
written atomically to <data folder>/news.db.enc; the written file is read back and decrypted once to prove it opens. Locking
(logout, idle time-out, closing the app) writes the file, closes the in-memory database and drops the key.

States and the only allowed moves:

  pending  -> approved   approve(): no blocking problem, and the rights tick for Review items
  pending  -> rejected   reject(): a private reason is required
  approved -> pending    edit() of an approved item, or unapprove()
  rejected -> pending    restore()
  approved -> published  mark_published(): reserved for the export step of phase 3; nothing in phase 2 calls it

Thread safety: the web server handles one request at a time (web.App.lock), so the in-memory connection is opened with
check_same_thread=False and never used by two threads at once.

The publishing queue is every approved item that also passes schema.publish_problems(); it is a view, nothing is exported.
"""
import datetime as dt
import json
import os
import re
import sqlite3

from . import process as Q
from . import schema as SC
from . import text as T
from . import vault as V

DB_NAME = "news.db.enc"
DIRECTORY_NAME = "stock_directory.json"
BACKUP_DIR = "backups"
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS items (
  id TEXT PRIMARY KEY, state TEXT NOT NULL, stream TEXT NOT NULL, published_at TEXT, added_at TEXT NOT NULL,
  updated_at TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT, at TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL);
"""
EDITABLE = ("headline", "summary", "categories", "symbol", "isin", "company", "source_name", "source_url", "source_headline",
            "source_text", "date", "time", "note", "market_wide")


class StoreError(Exception):
    pass


def stamp(t=None):
    return Q.stamp(t or Q.now_ist())


class Store:
    def __init__(self, data_dir):
        self.data_dir = os.path.abspath(data_dir)
        self.db_path = os.path.join(self.data_dir, DB_NAME)
        self.backup_dir = os.path.join(self.data_dir, BACKUP_DIR)
        self.conn = None
        self.key = None

    # ------------------------------------------------------------------------------------------------ lifecycle
    def exists(self):
        return os.path.exists(self.db_path) or os.path.exists(self.db_path + ".prev")

    @property
    def unlocked(self):
        return self.conn is not None and self.key is not None and self.key.data_key is not None

    def create(self, password):
        if self.exists():
            raise StoreError("a database already exists in this folder")
        os.makedirs(self.data_dir, exist_ok=True)
        self.key = V.Key.create(password)
        self.conn = sqlite3.connect(":memory:", check_same_thread=False)
        self.conn.executescript(SCHEMA_SQL)
        self.conn.execute("INSERT INTO meta VALUES ('schema_version', ?)", (str(SC.SCHEMA_VERSION),))
        self.conn.execute("INSERT INTO meta VALUES ('created_at', ?)", (stamp(),))
        self._event(None, "database_created", "")
        self.save()

    def unlock(self, password):
        path = self.db_path if os.path.exists(self.db_path) else self.db_path + ".prev"
        if not os.path.exists(path):
            raise StoreError("no database yet")
        key, plain, _ = V.open_sealed(V.read_file(path), password, expect_kind="database")
        self._load_bytes(plain)
        self.key = key
        self._event(None, "unlocked", "")
        self.save()

    def _load_bytes(self, plain):
        conn = sqlite3.connect(":memory:", check_same_thread=False)
        try:
            conn.deserialize(plain)
            conn.executescript(SCHEMA_SQL)
            ok = conn.execute("PRAGMA integrity_check").fetchone()[0]
            ver = conn.execute("SELECT v FROM meta WHERE k='schema_version'").fetchone()
        except sqlite3.DatabaseError:
            conn.close()
            raise StoreError("the database inside the file is damaged")
        if ok != "ok" or not ver or ver[0] != str(SC.SCHEMA_VERSION):
            conn.close()
            raise StoreError("the database inside the file is damaged or from another version")
        if self.conn is not None:
            self.conn.close()
        self.conn = conn

    def lock(self):
        if self.unlocked:
            self._event(None, "locked", "")
            self.save()
        if self.conn is not None:
            self.conn.close()
        self.conn = None
        if self.key is not None:
            self.key.forget()
        self.key = None

    def _need(self):
        if not self.unlocked:
            raise StoreError("locked")

    def save(self):
        self._need()
        self.conn.commit()
        plain = self.conn.serialize()
        blob = V.seal(self.key, plain, kind="database")
        V.atomic_write(self.db_path, blob)
        if V.open_with_key(V.read_file(self.db_path), self.key) != plain:      # read back: the file on disk must open
            raise StoreError("the encrypted file did not read back correctly")

    def _event(self, item_id, action, detail):
        self.conn.execute("INSERT INTO events (item_id, at, action, detail) VALUES (?,?,?,?)", (item_id, stamp(), action, detail))

    # ------------------------------------------------------------------------------------------------ items
    def _put(self, item):
        problems = SC.check_item(item)
        if problems:
            raise StoreError("refused a malformed item: %s" % "; ".join(problems))
        self.conn.execute("INSERT OR REPLACE INTO items (id, state, stream, published_at, added_at, updated_at, data) VALUES (?,?,?,?,?,?,?)",
                          (item["id"], item["state"], item["stream"], item["published_at"], item["added_at"], stamp(),
                           json.dumps(item, ensure_ascii=False, sort_keys=True)))

    def get(self, item_id):
        self._need()
        row = self.conn.execute("SELECT data FROM items WHERE id=?", (item_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def items(self, state=None, stream=None):
        self._need()
        q, args = "SELECT data FROM items WHERE 1=1", []
        if state:
            q += " AND state=?"
            args.append(state)
        if stream:
            q += " AND stream=?"
            args.append(stream)
        q += " ORDER BY COALESCE(published_at, added_at) DESC, added_at DESC"
        return [json.loads(r[0]) for r in self.conn.execute(q, args)]

    def counts(self):
        self._need()
        out = {s: 0 for s in SC.STATES}
        for state, n in self.conn.execute("SELECT state, COUNT(*) FROM items GROUP BY state"):
            out[state] = n
        return out

    def events(self, item_id=None, limit=200):
        self._need()
        if item_id:
            rows = self.conn.execute("SELECT at, action, detail FROM events WHERE item_id=? ORDER BY seq DESC LIMIT ?", (item_id, limit))
        else:
            rows = self.conn.execute("SELECT at, action, detail FROM events ORDER BY seq DESC LIMIT ?", (limit,))
        return [{"at": a, "action": b, "detail": c} for a, b, c in rows]

    def add_drafts(self, drafts, directory, now=None):
        """Drafts -> pending items. An item whose id already exists is skipped (re-pasting the same row adds nothing).
        Returns (added items, skipped ids)."""
        self._need()
        existing = self.items()
        known = {it["id"] for it in existing}
        added, skipped = [], []
        pool = list(existing)
        for d in drafts:
            it = Q.prepare(d, directory, pool, now=now)
            if it["id"] in known:
                skipped.append(it["id"])
                continue
            self._put(it)
            self._event(it["id"], "added", "%s row %s" % (it["origin"].get("input"), it["origin"].get("row")))
            known.add(it["id"])
            pool.append(it)
            added.append(it)
        self.save()
        return added, skipped

    def _others(self, item_id):
        return [it for it in self.items() if it["id"] != item_id]

    def edit(self, item_id, fields, directory, now=None):
        """Apply the owner's edits and re-run every check. An approved item goes back to pending; the rights tick is cleared."""
        self._need()
        old = self.get(item_id)
        if old is None:
            raise StoreError("no such item")
        if old["state"] == "published":
            raise StoreError("a published item cannot be edited here; withdraw it in the export step (phase 3)")
        unknown = set(fields) - set(EDITABLE)
        if unknown:
            raise StoreError("not editable: %s" % ", ".join(sorted(unknown)))
        comp = old["company"] or {}
        published = old["published_at"] or ""
        draft = {
            "kind": old["kind"], "headline": old["headline"], "source_headline": old["source_headline"], "summary": old["summary"],
            "categories": "; ".join(old["categories"]), "symbol": comp.get("symbol", "MARKET-WIDE" if old["market_wide"] else ""),
            "isin": comp.get("isin", ""), "company": comp.get("name", ""), "source_name": old["source_name"], "source_url": old["source_url"],
            "source_text": old["source_text"], "note": old["note"], "published_at": old["published_at"],
            "origin": old["origin"], "warnings": [],
        }
        if fields.get("market_wide") in (True, "1", "on", "yes"):
            fields = dict(fields, symbol="MARKET-WIDE", isin="", company="")
        for k, v in fields.items():
            if k in ("date", "time", "market_wide"):
                continue
            draft[k] = v if not isinstance(v, list) else "; ".join(v)
        if "date" in fields or "time" in fields:
            from .parsing import parse_when
            date = fields.get("date", published[:10])
            time = fields.get("time", published[11:16] if "T" in published else "")
            pa, _, prob = parse_when(date, time)
            draft["published_at"] = pa
            if prob:
                draft["warnings"].append(prob)
        if "symbol" in fields and "isin" not in fields:
            draft["isin"] = ""
        if len(draft["source_text"] or "") > T.MAX_SOURCE_TEXT:
            raise StoreError("source text over %d characters is refused" % T.MAX_SOURCE_TEXT)
        new = Q.prepare(draft, directory, self._others(item_id), now=now)
        new["id"], new["added_at"], new["origin"] = old["id"], old["added_at"], old["origin"]
        new["state"] = "pending" if old["state"] == "approved" else old["state"]
        new["rejection_reason"] = old["rejection_reason"] if new["state"] == "rejected" else None
        self._put(new)
        changed = sorted(k for k in fields if k in EDITABLE)
        self._event(item_id, "edited", "fields: %s%s" % (", ".join(changed), "; returned to pending" if old["state"] == "approved" else ""))
        self.save()
        return new

    def approve(self, item_id, review_ticked=False, review_note="", now=None):
        self._need()
        it = self.get(item_id)
        if it is None:
            raise StoreError("no such item")
        if it["state"] != "pending":
            raise StoreError("only a pending item can be approved (this one is %s)" % it["state"])
        ok, why = Q.can_approve(it, review_ticked=review_ticked)
        if not ok:
            raise StoreError("cannot approve: " + "; ".join(why))
        t = stamp(now)
        if it["rights"]["status"] == "review":
            it["rights_review"] = {"ticked": True, "at": t, "note": (review_note or "")[:300]}
        it["state"], it["approved_at"] = "approved", t
        self._put(it)
        self._event(item_id, "approved", "rights %s" % it["rights"]["status"])
        self.save()
        return it

    def unapprove(self, item_id):
        self._need()
        it = self.get(item_id)
        if it is None or it["state"] != "approved":
            raise StoreError("only an approved item can be moved back to pending")
        it["state"], it["approved_at"], it["rights_review"] = "pending", None, None
        self._put(it)
        self._event(item_id, "unapproved", "")
        self.save()
        return it

    def reject(self, item_id, reason):
        self._need()
        reason = (reason or "").strip()
        if not reason:
            raise StoreError("a rejection needs a reason (kept private)")
        it = self.get(item_id)
        if it is None:
            raise StoreError("no such item")
        if it["state"] not in ("pending", "approved"):
            raise StoreError("only a pending or approved item can be rejected")
        it["state"], it["rejection_reason"], it["approved_at"], it["rights_review"] = "rejected", reason[:500], None, None
        self._put(it)
        self._event(item_id, "rejected", "")
        self.save()
        return it

    def restore(self, item_id):
        self._need()
        it = self.get(item_id)
        if it is None or it["state"] != "rejected":
            raise StoreError("only a rejected item can be restored")
        it["state"], it["rejection_reason"] = "pending", None
        self._put(it)
        self._event(item_id, "restored", "")
        self.save()
        return it

    def mark_published(self, item_ids, now=None):
        """Reserved for the phase 3 export step. Refuses anything not in the publishing queue."""
        self._need()
        queue = {it["id"] for it in self.queue()}
        bad = [i for i in item_ids if i not in queue]
        if bad:
            raise StoreError("not in the publishing queue: %s" % ", ".join(bad))
        t = stamp(now)
        for i in item_ids:
            it = self.get(i)
            it["state"], it["published_on"] = "published", t
            self._put(it)
            self._event(i, "published", "")
        self.save()

    # ------------------------------------------------------------------------------------------------ publishing queue (a view)
    def queue(self):
        return [it for it in self.items(state="approved") if not SC.publish_problems(it)]

    def held_back(self):
        """Approved items that are NOT in the queue, with the reasons."""
        return [(it, SC.publish_problems(it)) for it in self.items(state="approved") if SC.publish_problems(it)]

    def public_preview(self):
        """What the phase 3 export would contain: public records only, each validated. Nothing is written."""
        recs = [SC.public_record(it, it["approved_at"]) for it in self.queue()]
        for r in recs:
            bad = SC.validate_public(r)
            if bad:
                raise StoreError("a public record failed validation: %s" % "; ".join(bad))
        return recs

    # ------------------------------------------------------------------------------------------------ password, backup, restore
    def change_password(self, old_password, new_password):
        self._need()
        V.open_sealed(V.read_file(self.db_path), old_password, expect_kind="database")       # proves the old password
        self.key = self.key.rewrap(new_password)
        self._event(None, "password_changed", "")
        self.save()

    def backup(self, now=None):
        """Write an encrypted backup to <data folder>/backups/ and return its path. It opens with the current password."""
        self._need()
        self._event(None, "backup_created", "")
        self.save()
        t = now or Q.now_ist()
        os.makedirs(self.backup_dir, exist_ok=True)
        name = "news-admin-backup-%s.slnbackup" % t.strftime("%Y%m%d-%H%M%S")
        path = os.path.join(self.backup_dir, name)
        n = 1
        while os.path.exists(path):
            n += 1
            path = os.path.join(self.backup_dir, name.replace(".slnbackup", "-%d.slnbackup" % n))
        blob = V.seal(self.key, self.conn.serialize(), kind="backup")
        V.atomic_write(path, blob)
        if os.path.exists(path + ".prev"):
            os.remove(path + ".prev")
        return path

    def restore_backup(self, blob, password):
        """Replace the database with a backup. The backup's password is required; the current database is first saved as a backup.
        After a restore the panel uses the backup's password."""
        self._need()
        key, plain, header = V.open_sealed(blob, password, expect_kind="backup")
        probe = sqlite3.connect(":memory:", check_same_thread=False)
        try:
            probe.deserialize(plain)
            if probe.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise StoreError("the backup's database is damaged")
            rows = probe.execute("SELECT data FROM items").fetchall()
        except sqlite3.DatabaseError:
            raise StoreError("the backup's database is damaged")
        finally:
            probe.close()
        for (data,) in rows:
            if SC.check_item(json.loads(data)):
                raise StoreError("the backup holds a malformed item; nothing was restored")
        safety = self.backup()
        self._load_bytes(plain)
        self.key = key
        self._event(None, "restored_from_backup", "made %s; previous data kept in %s" % (header["created_at"], os.path.basename(safety)))
        self.save()
        return safety

    def list_backups(self):
        if not os.path.isdir(self.backup_dir):
            return []
        names = sorted((n for n in os.listdir(self.backup_dir) if n.endswith(".slnbackup")), reverse=True)
        return [{"name": n, "bytes": os.path.getsize(os.path.join(self.backup_dir, n))} for n in names]

    def backup_bytes(self, name):
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}\.slnbackup", name or "") or name.startswith("."):
            raise StoreError("not a backup name")
        path = os.path.join(self.backup_dir, name)
        if not os.path.exists(path):
            raise StoreError("no such backup")
        return V.read_file(path)
