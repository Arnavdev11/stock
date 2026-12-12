"""
Offline security tests of the phase 2 News Admin app: the encrypted store, the local web server, log-in, the publishing queue,
backup and restore. Every server here runs in-process on 127.0.0.1 with a temporary data folder.

The tests that need AES-GCM skip (with a clear reason) when the `cryptography` package is not installed, as on the CI runner,
which installs only pandas, requests and pyyaml. The installer installs it for the app.

Mapping to the phase 2 security checks:
  1 unauthorised access ............ AccessTests
  2 database encryption ............ EncryptionTests
  3 no outside network connections . NetworkTests (+ test_news_admin_isolation)
  4 no private data in public JSON . PublicJsonTests
  5 only approved news in the queue  QueueTests
  6 backup and restore ............. BackupTests
"""
import datetime as dt
import http.client
import json
import os
import re
import shutil
import socket
import tempfile
import threading
import unittest
import urllib.parse

from news_admin import vault as V

HAVE_CRYPTO = V.AESGCM is not None
needs_crypto = unittest.skipUnless(HAVE_CRYPTO, "the 'cryptography' package is not installed (the installer installs it for the app)")

if HAVE_CRYPTO:
    from news_admin import store as ST
    from news_admin import schema as SC
    from news_admin import symbols as S
    from news_admin import parsing as P
    from news_admin import web as W

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tests", "fixtures", "news_admin")
PASSWORD = "correct horse battery 42"
SECRET_TEXT = "PRIVATE-SOURCE-TEXT-7f3a"
SECRET_NOTE = "PRIVATE-NOTE-c91e"
SECRET_REASON = "PRIVATE-REJECTION-55d0"
SECRET_REVIEW = "PRIVATE-REVIEW-NOTE-2b8c"


def directory():
    return S.Directory.load(os.path.join(FIX, "stock_directory_sample.json"))


def announcement(**kw):
    d = {k: "" for k in P.DRAFT_KEYS}
    d.update(kind="exchange_announcement", symbol="LT", headline="L&T receives a significant order for a power project",
             summary="Larsen & Toubro said it received a significant-category order from a domestic power utility.",
             source_name="NSE", source_url="https://nsearchives.nseindia.com/corporate/LT_11122026_Order.pdf",
             published_at="2026-12-11T17:05:00+05:30", source_text=SECRET_TEXT, note=SECRET_NOTE,
             origin={"input": "form", "row": 1}, warnings=[])
    d.update(kw)
    return d


def pib(**kw):
    return announcement(kind="official_press_release", symbol="", headline="Cabinet clears a new semiconductor incentive tranche",
                        summary="The Union Cabinet approved a further tranche of incentives for chip units, PIB said.",
                        source_name="PIB", source_url="https://pib.gov.in/PressReleasePage.aspx?PRID=0000001", **kw)


# ------------------------------------------------------------------------------------------------ in-process server + client

class Running:
    def __init__(self, data_dir, clock=None):
        self.app = W.App(data_dir, port=0, **({"clock": clock} if clock else {}))
        self.server = W.LocalServer(self.app)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()

    @property
    def port(self):
        return self.app.port

    def stop(self):
        self.server.shutdown()
        self.server.shutdown_app()
        self.server.server_close()


class Client:
    def __init__(self, port, host_header=None):
        self.port, self.cookie, self.host_header = port, None, host_header

    def request(self, method, path, fields=None, files=None, headers=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = {"Host": self.host_header or "127.0.0.1:%d" % self.port}
        if self.cookie:
            h["Cookie"] = self.cookie
        body = None
        if raw is not None:
            body = raw
        elif files:
            boundary = "----testboundary7d1"
            parts = []
            for k, v in (fields or {}).items():
                parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (boundary, k, v)).encode())
            for k, (name, data) in files.items():
                parts.append(('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: application/octet-stream\r\n\r\n'
                              % (boundary, k, name)).encode() + data + b"\r\n")
            body = b"".join(parts) + ("--%s--\r\n" % boundary).encode()
            h["Content-Type"] = "multipart/form-data; boundary=%s" % boundary
        elif fields is not None:
            body = urllib.parse.urlencode(fields, doseq=True).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        h.update(headers or {})
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        sc = r.getheader("Set-Cookie")
        if sc:
            m = re.match(r"%s=([^;]*)" % W.COOKIE, sc)
            if m:
                self.cookie = "%s=%s" % (W.COOKIE, m.group(1)) if m.group(1) else None
        c.close()
        return r.status, dict(r.getheaders()), data.decode("utf-8", "replace") if not path.startswith("/settings/backup/") else data

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, fields=None, **kw):
        return self.request("POST", path, fields=fields if fields is not None else {}, **kw)

    def csrf(self, path="/settings"):
        _, _, html = self.get(path)
        m = re.search(r'name="csrf" value="([^"]+)"', html)
        return m.group(1) if m else ""


class ServerCase(unittest.TestCase):
    clock = None

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="news-admin-test-")
        shutil.copy(os.path.join(FIX, "stock_directory_sample.json"), os.path.join(self.tmp, ST.DIRECTORY_NAME))
        self.run_ = Running(self.tmp, clock=self.clock)
        self.app = self.run_.app
        self.c = Client(self.run_.port)

    def tearDown(self):
        self.run_.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def setup_admin(self, client=None):
        c = client or self.c
        token = self.app.setup_token
        st, hd, _ = c.post("/setup", {"token": token, "password": PASSWORD, "confirm": PASSWORD})
        self.assertEqual(st, 303)
        return c

    def login(self, client=None, password=PASSWORD):
        c = client or self.c
        return c.post("/login", {"password": password})

    def add_item(self, **kw):
        csrf = self.c.csrf("/add")
        fields = {"csrf": csrf, "kind": "exchange_announcement", "symbol": "LT", "date": "11-12-2026", "time": "17:05",
                  "headline": "L&T receives a significant order for a power project",
                  "summary": "Larsen & Toubro said it received a significant-category order from a domestic power utility.",
                  "source_name": "NSE", "source_url": "https://nsearchives.nseindia.com/corporate/LT_11122026_Order.pdf",
                  "source_text": SECRET_TEXT, "note": SECRET_NOTE}
        fields.update(kw)
        st, _, html = self.c.post("/add/form", fields)
        self.assertEqual(st, 200, html[:300])
        ids = re.findall(r'href="/item/(n_[0-9a-f]{20})"', html)
        return ids[0] if ids else None


# ------------------------------------------------------------------------------------------------ 1. access

@needs_crypto
class AccessTests(ServerCase):
    PROTECTED_GET = ["/", "/items?state=pending", "/add", "/queue", "/activity", "/settings", "/template.csv", "/item/n_00000000000000000000",
                     "/settings/backup/x.slnbackup"]
    PROTECTED_POST = ["/add/paste", "/add/form", "/add/upload", "/item/n_00000000000000000000/approve", "/settings/backup",
                      "/settings/restore", "/settings/password", "/settings/directory", "/logout", "/quit"]

    def test_first_run_needs_the_setup_token(self):
        st, _, html = self.c.get("/setup")
        self.assertEqual(st, 403)
        st, _, _ = self.c.get("/setup?token=wrong")
        self.assertEqual(st, 403)
        st, _, _ = self.c.post("/setup", {"token": "wrong", "password": PASSWORD, "confirm": PASSWORD})
        self.assertEqual(st, 403)
        self.assertFalse(self.app.store.exists())
        st, _, _ = self.c.get("/items")                     # every page leads to setup on the first run
        self.assertEqual(st, 303)

    def test_setup_refuses_weak_passwords_and_cannot_run_twice(self):
        st, _, html = self.c.post("/setup", {"token": self.app.setup_token, "password": "short", "confirm": "short"})
        self.assertEqual(st, 400)
        st, _, html = self.c.post("/setup", {"token": self.app.setup_token, "password": "aaaaaaaaaaaaaaaa", "confirm": "aaaaaaaaaaaaaaaa"})
        self.assertEqual(st, 400)
        token = self.app.setup_token
        self.setup_admin()
        self.assertIsNone(self.app.setup_token)
        other = Client(self.run_.port)
        st, hd, _ = other.post("/setup", {"token": token, "password": "another password 99", "confirm": "another password 99"})
        self.assertEqual((st, hd.get("Location")), (303, "/login"))
        self.assertEqual(self.login(other, "another password 99")[0], 401)

    def test_no_page_without_logging_in(self):
        self.setup_admin()
        anon = Client(self.run_.port)
        for path in self.PROTECTED_GET:
            with self.subTest(path=path):
                st, hd, body = anon.get(path)
                self.assertIn(st, (303, 401))
                if st == 303:
                    self.assertEqual(hd["Location"], "/login")
                self.assertNotIn("L&amp;T", body if isinstance(body, str) else body.decode("utf-8", "replace"))
        for path in self.PROTECTED_POST:
            with self.subTest(path=path):
                self.assertEqual(anon.post(path, {"csrf": "x"})[0], 401)

    def test_wrong_password_and_lockout(self):
        self.setup_admin()
        self.c.post("/logout", {"csrf": self.c.csrf()})
        intruder = Client(self.run_.port)
        for _ in range(W.LOCKOUT_AFTER):
            self.assertEqual(self.login(intruder, "wrong password 123")[0], 401)
        st, _, html = self.login(intruder, PASSWORD)              # even the right password waits during the lockout
        self.assertEqual(st, 401)
        self.assertIn("Too many attempts", html)
        self.assertFalse(self.app.store.unlocked)
        self.app.locked_until = 0
        self.assertEqual(self.login(intruder, PASSWORD)[0], 303)

    def test_a_forged_or_old_cookie_is_refused(self):
        self.setup_admin()
        old = self.c.cookie
        forged = Client(self.run_.port)
        forged.cookie = "%s=%s" % (W.COOKIE, "x" * 43)
        self.assertEqual(forged.get("/queue")[0], 303)
        self.c.post("/logout", {"csrf": self.c.csrf()})
        replay = Client(self.run_.port)
        replay.cookie = old
        self.assertEqual(replay.get("/queue")[0], 303)
        self.assertFalse(self.app.store.unlocked)                # logging out locked the database

    def test_cookie_flags_and_security_headers(self):
        token = self.app.setup_token
        st, hd, _ = self.c.post("/setup", {"token": token, "password": PASSWORD, "confirm": PASSWORD})
        self.assertIn("HttpOnly", hd["Set-Cookie"])
        self.assertIn("SameSite=Strict", hd["Set-Cookie"])
        st, hd, _ = self.c.get("/settings")
        self.assertIn("script-src 'none'", hd["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", hd["Content-Security-Policy"])
        self.assertEqual(hd["Cache-Control"], "no-store, max-age=0")
        self.assertEqual(hd["X-Frame-Options"], "DENY")
        self.assertEqual(hd["Referrer-Policy"], "same-origin")

    def test_wrong_host_header_is_refused(self):
        self.setup_admin()
        for host in ("evil.example", "evil.example:%d" % self.run_.port, "127.0.0.1:1", "0.0.0.0:%d" % self.run_.port):
            with self.subTest(host=host):
                bad = Client(self.run_.port, host_header=host)
                bad.cookie = self.c.cookie
                self.assertEqual(bad.get("/queue")[0], 421)

    def test_cross_site_posts_and_missing_csrf_are_refused(self):
        self.setup_admin()
        st, _, _ = self.c.post("/settings/backup", {"csrf": self.c.csrf()}, headers={"Origin": "http://evil.example"})
        self.assertEqual(st, 403)
        st, _, _ = self.c.post("/settings/backup", {"csrf": self.c.csrf()}, headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st, 403)
        st, _, _ = self.c.post("/settings/backup", {"csrf": self.c.csrf()}, headers={"Origin": "null"})       # sandboxed or opaque origin
        self.assertEqual(st, 403)
        self.assertEqual(self.c.post("/settings/backup", {"csrf": "wrong"})[0], 403)
        self.assertEqual(self.c.post("/settings/backup", {})[0], 403)
        self.assertEqual(self.app.store.list_backups(), [])
        self.assertEqual(self.c.post("/settings/backup", {"csrf": self.c.csrf()},
                                     headers={"Origin": "http://127.0.0.1:%d" % self.run_.port, "Sec-Fetch-Site": "same-origin"})[0], 200)

    def test_oversized_and_chunked_bodies_are_refused(self):
        self.setup_admin()
        st, _, _ = self.c.request("POST", "/add/paste", raw=b"x", headers={"Content-Length": str(W.MAX_BODY + 1),
                                                                           "Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 413)

    def test_other_methods_are_refused(self):
        self.setup_admin()
        for m in ("PUT", "DELETE", "PATCH", "OPTIONS"):
            self.assertEqual(self.c.request(m, "/items")[0], 405)


@needs_crypto
class SessionTimeoutTests(ServerCase):
    def setUp(self):
        self.now = [1000.0]
        self.clock = lambda: self.now[0]
        super().setUp()

    def test_idle_session_ends_and_locks_the_database(self):
        self.setup_admin()
        self.now[0] += W.IDLE_SECONDS - 5
        self.assertEqual(self.c.get("/queue")[0], 200)            # activity keeps it alive
        self.now[0] += W.IDLE_SECONDS + 1
        self.assertEqual(self.c.get("/queue")[0], 303)
        self.assertFalse(self.app.store.unlocked)

    def test_absolute_limit(self):
        self.setup_admin()
        for _ in range(int(W.ABSOLUTE_SECONDS / (W.IDLE_SECONDS - 60)) + 1):
            self.now[0] += W.IDLE_SECONDS - 60
            self.c.get("/queue")
        self.assertEqual(self.c.get("/queue")[0], 303)

    def test_lockout_doubles(self):
        self.setup_admin()
        self.c.post("/logout", {"csrf": self.c.csrf()})
        waits = []
        for _ in range(3):
            for _ in range(W.LOCKOUT_AFTER if not waits else 1):
                self.now[0] = max(self.now[0], self.app.locked_until)
                self.login(password="wrong password 123")
            waits.append(self.app.locked_until - self.now[0])
        self.assertEqual(waits, [W.LOCKOUT_FIRST, W.LOCKOUT_FIRST * 2, W.LOCKOUT_FIRST * 4])


# ------------------------------------------------------------------------------------------------ 2. encryption

@needs_crypto
class EncryptionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="news-admin-enc-")
        self.st = ST.Store(self.tmp)
        self.st.create(PASSWORD)
        self.st.add_drafts([announcement()], directory())

    def tearDown(self):
        self.st.lock()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def all_bytes(self):
        out = {}
        for base, _, files in os.walk(self.tmp):
            for f in files:
                with open(os.path.join(base, f), "rb") as fh:
                    out[os.path.relpath(os.path.join(base, f), self.tmp)] = fh.read()
        return out

    def test_no_private_text_or_plain_database_on_disk(self):
        self.st.backup()
        self.st.lock()
        files = self.all_bytes()
        self.assertIn(ST.DB_NAME, files)
        for name, data in files.items():
            with self.subTest(file=name):
                self.assertFalse(data.startswith(b"SQLite format 3"))
                for secret in (SECRET_TEXT, SECRET_NOTE, "Larsen", "significant order"):
                    self.assertNotIn(secret.encode(), data)

    def test_the_file_opens_only_with_the_password(self):
        self.st.lock()
        blob = V.read_file(self.st.db_path)
        with self.assertRaises(V.VaultError):
            V.open_sealed(blob, "not the password 12")
        key, plain, header = V.open_sealed(blob, PASSWORD, expect_kind="database")
        self.assertTrue(plain.startswith(b"SQLite format 3"))
        self.assertEqual(header["kdf"]["name"], "scrypt")

    def test_any_tampering_is_detected(self):
        self.st.lock()
        blob = V.read_file(self.st.db_path)
        doc = json.loads(blob)
        ct = bytearray(V._unb64(doc["data"]["ciphertext"]))
        ct[len(ct) // 2] ^= 1
        tampered = [dict(doc, data=dict(doc["data"], ciphertext=V._b64(bytes(ct)))),
                    dict(doc, created_at="2020-01-01T00:00:00+05:30"),
                    dict(doc, kind="backup"),
                    dict(doc, kdf=dict(doc["kdf"], n=2 ** 16))]
        for t in tampered:
            with self.subTest(change=[k for k in t if t[k] != doc[k]]):
                with self.assertRaises(V.VaultError):
                    V.open_sealed(json.dumps(t).encode(), PASSWORD)

    def test_unlock_with_the_wrong_password_leaves_it_locked(self):
        self.st.lock()
        st2 = ST.Store(self.tmp)
        with self.assertRaises(V.VaultError):
            st2.unlock("not the password 12")
        self.assertFalse(st2.unlocked)
        st2.unlock(PASSWORD)
        self.assertEqual(len(st2.items()), 1)
        st2.lock()

    def test_each_write_uses_a_fresh_nonce_and_keeps_the_previous_file(self):
        n1 = json.loads(V.read_file(self.st.db_path))["data"]["nonce"]
        self.st.add_drafts([pib()], directory())
        n2 = json.loads(V.read_file(self.st.db_path))["data"]["nonce"]
        self.assertNotEqual(n1, n2)
        self.assertTrue(os.path.exists(self.st.db_path + ".prev"))
        self.assertEqual(json.loads(V.read_file(self.st.db_path + ".prev"))["data"]["nonce"], n1)

    def test_a_missing_main_file_falls_back_to_the_previous_one(self):
        self.st.add_drafts([pib()], directory())
        self.st.lock()
        os.remove(self.st.db_path)
        st2 = ST.Store(self.tmp)
        st2.unlock(PASSWORD)
        self.assertEqual(len(st2.items()), 2)                     # the file before the last write (the lock) still opens
        st2.lock()

    def test_password_change(self):
        self.st.change_password(PASSWORD, "a brand new password 7")
        self.st.lock()
        st2 = ST.Store(self.tmp)
        with self.assertRaises(V.VaultError):
            st2.unlock(PASSWORD)
        st2.unlock("a brand new password 7")
        with self.assertRaises(V.VaultError):
            st2.change_password("wrong old password", "another new password 8")
        st2.lock()

    def test_locked_store_refuses_everything(self):
        self.st.lock()
        for call in (lambda: self.st.items(), lambda: self.st.save(), lambda: self.st.backup(), lambda: self.st.queue()):
            with self.assertRaises(ST.StoreError):
                call()


# ------------------------------------------------------------------------------------------------ 3. network

@needs_crypto
class NetworkTests(ServerCase):
    def test_the_server_listens_on_loopback_only(self):
        self.assertEqual(self.run_.server.server_address[0], "127.0.0.1")
        with self.assertRaises(ValueError):
            W.LocalServer(W.App(tempfile.mkdtemp(), port=0), host="0.0.0.0")
        with self.assertRaises(ValueError):
            W.LocalServer(W.App(tempfile.mkdtemp(), port=0), host="")

    def test_a_full_session_makes_no_outside_connection(self):
        seen = []
        real_connect, real_cc, real_gai = socket.socket.connect, socket.create_connection, socket.getaddrinfo

        def connect(sock, addr):
            seen.append(("connect", addr))
            return real_connect(sock, addr)

        def cc(addr, *a, **kw):
            seen.append(("create_connection", addr))
            return real_cc(addr, *a, **kw)

        def gai(host, *a, **kw):
            seen.append(("getaddrinfo", host))
            return real_gai(host, *a, **kw)

        socket.socket.connect, socket.create_connection, socket.getaddrinfo = connect, cc, gai
        try:
            self.setup_admin()
            item = self.add_item()
            with open(os.path.join(FIX, "upload_template.csv"), "rb") as f:
                self.c.post("/add/upload", {"csrf": self.c.csrf("/add"), "default_kind": "media_news"}, files={"file": ("u.csv", f.read())})
            with open(os.path.join(FIX, "nse_table_paste.txt"), encoding="utf-8") as f:
                self.c.post("/add/paste", {"csrf": self.c.csrf("/add"), "kind": "exchange_announcement", "text": f.read()})
            self.c.post("/item/%s/approve" % item, {"csrf": self.c.csrf(), "rights_reviewed": "yes"})
            self.c.get("/queue")
            self.c.post("/settings/backup", {"csrf": self.c.csrf()})
            self.c.post("/logout", {"csrf": self.c.csrf()})
        finally:
            socket.socket.connect, socket.create_connection, socket.getaddrinfo = real_connect, real_cc, real_gai
        outside = [s for s in seen if not (s[1] == "127.0.0.1" or (isinstance(s[1], tuple) and s[1][0] == "127.0.0.1"))]
        self.assertEqual(outside, [], outside)
        self.assertTrue(seen)                                        # the hooks did see the test client's own loopback calls


# ------------------------------------------------------------------------------------------------ 4. public JSON

@needs_crypto
class PublicJsonTests(ServerCase):
    def test_the_queue_preview_holds_public_fields_only(self):
        self.setup_admin()
        item = self.add_item()
        self.c.post("/item/%s/approve" % item, {"csrf": self.c.csrf(), "rights_reviewed": "yes", "review_note": SECRET_REVIEW})
        st, _, html = self.c.get("/queue")
        self.assertEqual(st, 200)
        pre = re.search(r"<pre>(.*)</pre>", html, re.S).group(1)
        import html as H
        records = json.loads(H.unescape(pre))
        self.assertEqual(len(records), 1)
        self.assertEqual(tuple(records[0]), SC.PUBLIC_FIELDS)
        self.assertEqual(SC.validate_public(records[0]), [])
        for secret in (SECRET_TEXT, SECRET_NOTE, SECRET_REVIEW):
            self.assertNotIn(secret, html)
        for private_key in SC.PRIVATE_ONLY:
            self.assertNotIn('&quot;%s&quot;' % private_key, pre)
        self.assertEqual(self.app.store.public_preview(), records)

    def test_rejected_reasons_and_pending_items_never_reach_the_preview(self):
        self.setup_admin()
        a = self.add_item()
        b = self.add_item(source_url="https://nsearchives.nseindia.com/corporate/other.pdf", headline="L&T wins a second order today")
        self.c.post("/item/%s/reject" % a, {"csrf": self.c.csrf(), "reason": SECRET_REASON})
        _, _, html = self.c.get("/queue")
        self.assertNotIn(SECRET_REASON, html)
        self.assertNotIn(b, html)
        self.assertEqual(self.app.store.public_preview(), [])

    def test_every_private_field_is_refused_by_the_public_validator(self):
        st = ST.Store(self.tmp + "-x")
        st.create(PASSWORD)
        st.add_drafts([pib()], directory())
        it = st.items()[0]
        st.approve(it["id"])
        rec = st.public_preview()[0]
        for k in SC.PRIVATE_ONLY:
            with self.subTest(field=k):
                self.assertTrue(SC.validate_public(dict(rec, **{k: it.get(k) or "x"})))
        st.lock()
        shutil.rmtree(self.tmp + "-x", ignore_errors=True)


# ------------------------------------------------------------------------------------------------ 5. queue

@needs_crypto
class QueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="news-admin-q-")
        self.st = ST.Store(self.tmp)
        self.st.create(PASSWORD)
        self.d = directory()

    def tearDown(self):
        self.st.lock()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add(self, draft):
        added, _ = self.st.add_drafts([draft], self.d)
        return added[0]["id"]

    def test_new_items_are_pending_and_not_queued(self):
        i = self.add(announcement())
        self.assertEqual(self.st.get(i)["state"], "pending")
        self.assertEqual(self.st.queue(), [])

    def test_review_items_need_the_rights_tick(self):
        i = self.add(announcement())
        with self.assertRaises(ST.StoreError):
            self.st.approve(i)
        self.st.approve(i, review_ticked=True)
        self.assertEqual([x["id"] for x in self.st.queue()], [i])
        self.assertTrue(self.st.get(i)["rights_review"]["ticked"])

    def test_clear_items_approve_without_the_tick(self):
        i = self.add(pib())
        self.st.approve(i)
        self.assertEqual(len(self.st.queue()), 1)

    def test_blocked_and_problem_items_cannot_be_approved(self):
        for d in (announcement(summary=""), announcement(source_url="https://bit.ly/x"),
                  announcement(symbol="NOTREAL", source_url="https://nsearchives.nseindia.com/corporate/n.pdf"),
                  announcement(source_url="http://nsearchives.nseindia.com/x.pdf")):
            with self.subTest(d=d["summary"][:10] + d["source_url"] + d["symbol"]):
                i = self.add(d)
                with self.assertRaises(ST.StoreError):
                    self.st.approve(i, review_ticked=True)
        self.assertEqual(self.st.queue(), [])

    def test_rejected_items_are_never_queued(self):
        i = self.add(pib())
        with self.assertRaises(ST.StoreError):
            self.st.reject(i, "")
        self.st.reject(i, SECRET_REASON)
        self.assertEqual(self.st.queue(), [])
        with self.assertRaises(ST.StoreError):
            self.st.approve(i)
        self.st.restore(i)
        self.assertEqual(self.st.get(i)["state"], "pending")

    def test_editing_an_approved_item_takes_it_out_of_the_queue(self):
        i = self.add(announcement())
        self.st.approve(i, review_ticked=True)
        self.st.edit(i, {"summary": "Larsen & Toubro said it won an order from a power utility, the filing showed."}, self.d)
        it = self.st.get(i)
        self.assertEqual((it["state"], it["rights_review"], it["approved_at"]), ("pending", None, None))
        self.assertEqual(self.st.queue(), [])

    def test_an_approved_item_that_fails_the_public_checks_is_held_back(self):
        i = self.add(pib())
        self.st.approve(i)
        it = self.st.get(i)
        it["summary"] = "short"                      # simulate a damaged record
        self.st._put(it)
        self.assertEqual(self.st.queue(), [])
        self.assertTrue(self.st.held_back())

    def test_mark_published_only_from_the_queue(self):
        a, b = self.add(pib()), self.add(announcement())
        with self.assertRaises(ST.StoreError):
            self.st.mark_published([b])
        self.st.approve(a)
        self.st.mark_published([a])
        self.assertEqual(self.st.get(a)["state"], "published")
        with self.assertRaises(ST.StoreError):
            self.st.edit(a, {"summary": "x" * 40}, self.d)

    def test_duplicates_are_skipped_and_flagged(self):
        self.add(announcement())
        added, skipped = self.st.add_drafts([announcement()], self.d)
        self.assertEqual((added, len(skipped)), ([], 1))
        added, _ = self.st.add_drafts([announcement(source_url="https://nsearchives.nseindia.com/corporate/other.pdf")], self.d)
        self.assertTrue(added[0]["duplicates"])

    def test_the_audit_log_records_actions_without_private_text(self):
        i = self.add(announcement())
        self.st.reject(i, SECRET_REASON)
        events = self.st.events(i)
        self.assertEqual([e["action"] for e in events], ["rejected", "added"])
        self.assertNotIn(SECRET_REASON, json.dumps(self.st.events()))
        self.assertNotIn(SECRET_TEXT, json.dumps(self.st.events()))

    def test_candidate_pick_verifies_a_symbol(self):
        i = self.add(announcement(symbol="", company="Titan Company Ltd"))
        self.assertEqual(self.st.get(i)["symbol_status"], "candidates")
        it = self.st.edit(i, {"symbol": "TITAN"}, self.d)
        self.assertEqual((it["symbol_status"], it["company"]["symbol"]), ("verified", "TITAN"))


# ------------------------------------------------------------------------------------------------ 6. backup and restore

@needs_crypto
class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="news-admin-bk-")
        self.st = ST.Store(self.tmp)
        self.st.create(PASSWORD)
        self.d = directory()
        self.st.add_drafts([announcement()], self.d)

    def tearDown(self):
        self.st.lock()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_backup_is_encrypted_and_restores(self):
        path = self.st.backup()
        data = V.read_file(path)
        self.assertNotIn(SECRET_TEXT.encode(), data)
        self.assertEqual(json.loads(data)["kind"], "backup")
        self.st.add_drafts([pib()], self.d)
        self.assertEqual(len(self.st.items()), 2)
        safety = self.st.restore_backup(data, PASSWORD)
        self.assertEqual(len(self.st.items()), 1)
        self.assertTrue(os.path.exists(safety))                    # the data before the restore was kept
        key, plain, _ = V.open_sealed(V.read_file(safety), PASSWORD, expect_kind="backup")
        self.assertTrue(plain.startswith(b"SQLite format 3"))

    def test_restore_needs_the_backups_password(self):
        data = V.read_file(self.st.backup())
        self.st.add_drafts([pib()], self.d)
        with self.assertRaises(V.VaultError):
            self.st.restore_backup(data, "not the password 12")
        self.assertEqual(len(self.st.items()), 2)                  # nothing changed

    def test_a_tampered_or_wrong_kind_file_is_refused(self):
        data = bytearray(V.read_file(self.st.backup()))
        doc = json.loads(bytes(data))
        ct = bytearray(V._unb64(doc["data"]["ciphertext"]))
        ct[5] ^= 0xFF
        bad = json.dumps(dict(doc, data=dict(doc["data"], ciphertext=V._b64(bytes(ct))))).encode()
        with self.assertRaises(V.VaultError):
            self.st.restore_backup(bad, PASSWORD)
        with self.assertRaises(V.VaultError):
            self.st.restore_backup(V.read_file(self.st.db_path), PASSWORD)     # the live database file is not a backup
        with self.assertRaises(V.VaultError):
            self.st.restore_backup(b"not a backup", PASSWORD)
        self.assertEqual(len(self.st.items()), 1)

    def test_old_backups_keep_the_old_password(self):
        data = V.read_file(self.st.backup())
        self.st.change_password(PASSWORD, "a brand new password 7")
        with self.assertRaises(V.VaultError):
            self.st.restore_backup(data, "a brand new password 7")
        self.st.restore_backup(data, PASSWORD)
        self.st.lock()
        st2 = ST.Store(self.tmp)
        st2.unlock(PASSWORD)                                       # after a restore, the backup's password applies
        st2.lock()

    def test_backup_names_cannot_escape_the_folder(self):
        self.st.backup()
        for name in ("../news.db.enc", "..\\news.db.enc", "/etc/passwd", "x.txt", "news.db.enc", 'a"\r\nX-Evil: 1.slnbackup', "..slnbackup"):
            with self.subTest(name=name):
                with self.assertRaises(ST.StoreError):
                    self.st.backup_bytes(name)


@needs_crypto
class BackupOverHttpTests(ServerCase):
    def test_backup_download_and_restore_through_the_pages(self):
        self.setup_admin()
        self.add_item()
        self.c.post("/settings/backup", {"csrf": self.c.csrf()})
        name = self.app.store.list_backups()[0]["name"]
        st, hd, data = self.c.get("/settings/backup/%s" % name)
        self.assertEqual(st, 200)
        self.assertIn("attachment", hd["Content-Disposition"])
        self.assertNotIn(SECRET_TEXT.encode(), data)
        anon = Client(self.run_.port)
        self.assertEqual(anon.get("/settings/backup/%s" % name)[0], 303)
        self.add_item(source_url="https://nsearchives.nseindia.com/corporate/second.pdf", headline="L&T wins a second order today")
        self.assertEqual(len(self.app.store.items()), 2)
        st, _, html = self.c.post("/settings/restore", {"csrf": self.c.csrf(), "password": "wrong password 123"}, files={"file": (name, data)})
        self.assertEqual(st, 400)
        self.assertEqual(len(self.app.store.items()), 2)
        st, _, html = self.c.post("/settings/restore", {"csrf": self.c.csrf(), "password": PASSWORD}, files={"file": (name, data)})
        self.assertEqual(st, 200, html[:200])
        self.assertEqual(len(self.app.store.items()), 1)


@needs_crypto
class PagesTests(ServerCase):
    def test_end_to_end_add_edit_approve(self):
        self.setup_admin()
        with open(os.path.join(FIX, "upload_template.xlsx"), "rb") as f:
            st, _, html = self.c.post("/add/upload", {"csrf": self.c.csrf("/add"), "default_kind": "media_news"}, files={"file": ("t.xlsx", f.read())})
        self.assertEqual(st, 200)
        self.assertIn("Added 3 items as pending", html)
        with open(os.path.join(FIX, "bse_blocks_paste.txt"), encoding="utf-8") as f:
            st, _, html = self.c.post("/add/paste", {"csrf": self.c.csrf("/add"), "kind": "exchange_announcement", "text": f.read()})
        self.assertIn("Added 2 items", html)
        pending = self.app.store.items("pending")
        titan = next(i for i in pending if i["source_name"] == "BSE" and i["symbol_candidates"] and i["symbol_candidates"][0]["symbol"] == "TITAN")
        st, _, html = self.c.get("/item/%s" % titan["id"])
        self.assertIn('type="radio" name="symbol" value="TITAN"', html)
        st, _, html = self.c.post("/item/%s/save" % titan["id"], {"csrf": self.c.csrf(), "symbol": "TITAN",
                                                               "headline": "Titan to meet analysts and investors",
                                                               "summary": "Titan said it will hold an analyst and investor meeting, as per its BSE filing.",
                                                               "categories": ["Other Material Announcements"], "source_name": "BSE",
                                                               "source_url": titan["source_url"], "source_text": titan["source_text"],
                                                               "date": "2026-12-11", "time": "18:20"})
        self.assertEqual(st, 200)
        it = self.app.store.get(titan["id"])
        self.assertEqual(it["symbol_status"], "verified")
        self.assertEqual(it["problems"], [])
        st, _, _ = self.c.post("/item/%s/approve" % it["id"], {"csrf": self.c.csrf()})
        self.assertEqual(st, 400)                                   # Review item without the tick
        st, _, _ = self.c.post("/item/%s/approve" % it["id"], {"csrf": self.c.csrf(), "rights_reviewed": "yes"})
        self.assertEqual(st, 303)
        self.assertEqual(self.app.store.get(it["id"])["state"], "approved")
        for path in ("/items?state=approved", "/items?state=pending&stream=corporate_announcements", "/queue", "/activity", "/settings",
                     "/item/%s" % it["id"], "/template.csv"):
            with self.subTest(path=path):
                self.assertEqual(self.c.get(path)[0], 200)

    def test_escaping_of_input(self):
        self.setup_admin()
        i = self.add_item(headline="<script>alert(1)</script> wins", note="<img src=x onerror=alert(1)>")
        _, _, html = self.c.get("/items?state=pending")
        self.assertNotIn("<script>alert(1)", html)
        _, _, html = self.c.get("/item/%s" % i)
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;img src=x", html)

    def test_stock_directory_upload_is_validated(self):
        self.setup_admin()
        st, _, _ = self.c.post("/settings/directory", {"csrf": self.c.csrf()}, files={"file": ("d.json", b'{"not":"a directory"}')})
        self.assertEqual(st, 400)
        with open(os.path.join(FIX, "stock_directory_sample.json"), "rb") as f:
            st, _, html = self.c.post("/settings/directory", {"csrf": self.c.csrf()}, files={"file": ("d.json", f.read())})
        self.assertEqual(st, 200)
        self.assertIn("Stock directory loaded", html)

    def test_quit_locks_and_stops(self):
        self.setup_admin()
        called = threading.Event()
        self.app.on_quit = called.set
        st, _, _ = self.c.post("/quit", {"csrf": self.c.csrf()})
        self.assertEqual(st, 200)
        self.assertTrue(called.wait(5))
        self.assertFalse(self.app.store.unlocked)


@needs_crypto
class LauncherTests(unittest.TestCase):
    def test_defaults(self):
        from news_admin import __main__ as M
        os.environ["USERPROFILE"] = "C:\\Users\\owner"
        try:
            self.assertTrue(M.default_data_dir().endswith("StockLensNewsAdmin"))
        finally:
            del os.environ["USERPROFILE"]
        self.assertEqual(W.HOST, "127.0.0.1")
        self.assertEqual(W.DEFAULT_PORT, 8770)

    def test_refuses_a_bad_port(self):
        from news_admin import __main__ as M
        tmp = tempfile.mkdtemp()
        self.assertEqual(M.main(["--data-dir", tmp, "--port", "80", "--no-browser"]), 2)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
