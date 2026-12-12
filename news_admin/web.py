"""
news_admin/web.py - the local web server of the News Admin (this computer only).

Security rules enforced here:
  * binds to 127.0.0.1 only; any other address is refused at start-up. On Windows the port is opened with SO_EXCLUSIVEADDRUSE so
    no other program can bind the same port and intercept the browser;
  * every request must carry Host 127.0.0.1:<port> or localhost:<port> (stops DNS-rebinding pages from reaching the panel);
  * first-run setup needs the one-time setup token the launcher puts in the URL, so no other local program can claim the panel;
  * every page except log-in, setup and the stylesheet needs a session; the session cookie is HttpOnly and SameSite=Strict;
    sessions end after 15 minutes without activity or 8 hours in all, and ending a session locks (re-encrypts and closes) the database;
  * every POST needs the session's CSRF token and, when the browser sends one, a same-origin Origin header;
  * failed log-ins are slowed: after 5 failures the log-in is refused for 30 seconds, doubling up to 15 minutes;
  * request bodies are limited to 3 MB; responses carry a strict Content-Security-Policy (no scripts at all), no-store caching,
    no framing, and no referrer to other sites (same-origin: browsers then send a real Origin header on form posts);
  * request logging records the method and path only (never query strings, form fields or bodies).

The server makes no outbound connection of any kind.
"""
import datetime as dt
import email.parser
import email.policy
import hmac
import http.server
import json
import os
import secrets
import socket
import threading
import time
import urllib.parse

from . import pages as V
from . import parsing as P
from . import schema as SC
from . import symbols as S
from . import vault
from .store import Store, StoreError, DIRECTORY_NAME

HOST = "127.0.0.1"
DEFAULT_PORT = 8770
MAX_BODY = 3 * 1024 * 1024
IDLE_SECONDS = 15 * 60
ABSOLUTE_SECONDS = 8 * 3600
LOCKOUT_AFTER = 5
LOCKOUT_FIRST = 30
LOCKOUT_MAX = 15 * 60
COOKIE = "sl_news_admin"
CSP = ("default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'; "
       "connect-src 'none'; script-src 'none'; object-src 'none'")
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store, max-age=0",
    "Pragma": "no-cache",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}


class App:
    """State shared by all requests: the store, the session, the log-in throttle and the setup token."""

    def __init__(self, data_dir, port=DEFAULT_PORT, clock=time.monotonic):
        self.data_dir = os.path.abspath(data_dir)
        self.port = port
        self.store = Store(self.data_dir)
        self.clock = clock
        self.session = None                       # one admin, one session
        self.failures = 0
        self.locked_until = 0.0
        self.setup_token = secrets.token_urlsafe(24) if not self.store.exists() else None
        self.directory = self._load_directory()
        self.lock = threading.Lock()
        self.on_quit = None

    # -------------------------------------------------------------------------------------------- directory
    def _load_directory(self):
        path = os.path.join(self.data_dir, DIRECTORY_NAME)
        if not os.path.exists(path):
            return S.MissingDirectory()
        try:
            return S.Directory.load(path)
        except S.DirectoryError:
            return S.MissingDirectory()

    def load_directory_bytes(self, data):
        try:
            doc = json.loads(data.decode("utf-8-sig"))
            d = S.Directory.from_doc(doc)
        except (ValueError, UnicodeDecodeError, S.DirectoryError) as e:
            raise StoreError("not a usable stock_directory.json: %s" % e)
        vault.atomic_write(os.path.join(self.data_dir, DIRECTORY_NAME), json.dumps(doc).encode("utf-8"))
        prev = os.path.join(self.data_dir, DIRECTORY_NAME + ".prev")
        if os.path.exists(prev):
            os.remove(prev)
        self.directory = d
        return d

    def directory_text(self):
        if isinstance(self.directory, S.MissingDirectory):
            return "not loaded (symbols cannot be verified)"
        return "%d NSE symbols, built %s" % (len(self.directory), self.directory.built_on or "?")

    def setup_url(self):
        return "http://%s:%d/setup?%s" % (HOST, self.port, urllib.parse.urlencode({"token": self.setup_token})) if self.setup_token else None

    # -------------------------------------------------------------------------------------------- sessions
    def new_session(self):
        now = self.clock()
        self.session = {"token": secrets.token_urlsafe(32), "csrf": secrets.token_urlsafe(32), "created": now, "seen": now}
        return self.session

    def end_session(self):
        self.session = None
        self.store.lock()

    def check_session(self, token):
        s = self.session
        if not s or not token or not hmac.compare_digest(s["token"], token):
            return None
        now = self.clock()
        if now - s["seen"] > IDLE_SECONDS or now - s["created"] > ABSOLUTE_SECONDS or not self.store.unlocked:
            self.end_session()
            return None
        s["seen"] = now
        return s

    def throttle_wait(self):
        return max(0, int(self.locked_until - self.clock() + 0.999))

    def login(self, password):
        """-> (session or None, message)."""
        wait = self.throttle_wait()
        if wait:
            return None, "Too many attempts. Try again in %d seconds." % wait
        try:
            if self.store.unlocked:
                # already open (e.g. a second browser): the password must still be proved
                vault.open_sealed(vault.read_file(self.store.db_path), password, expect_kind="database")
            else:
                self.store.unlock(password)
        except (vault.VaultError, StoreError):
            self.failures += 1
            if self.failures >= LOCKOUT_AFTER:
                self.locked_until = self.clock() + min(LOCKOUT_MAX, LOCKOUT_FIRST * 2 ** (self.failures - LOCKOUT_AFTER))
            return None, "Wrong password."
        self.failures, self.locked_until = 0, 0.0
        return self.new_session(), ""


def make_handler(app):
    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "StockLensNewsAdmin"
        sys_version = ""
        timeout = 30
        protocol_version = "HTTP/1.0"         # one request per connection: no idle keep-alive connections

        # ------------------------------------------------------------------------------ plumbing
        def log_message(self, fmt, *args):          # method + path only; never query strings or bodies
            return

        def log_request(self, code="-", size="-"):
            return

        def _send(self, code, body=b"", ctype="text/html; charset=utf-8", headers=None):
            if isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _redirect(self, where, headers=None):
            self._send(303, b"", headers=dict(headers or {}, Location=where))

        def _host_ok(self):
            host = (self.headers.get("Host") or "").strip().lower()
            return host in ("127.0.0.1:%d" % app.port, "localhost:%d" % app.port)

        def _origin_ok(self):
            origin = self.headers.get("Origin")
            if origin is not None and origin.lower() not in ("http://127.0.0.1:%d" % app.port, "http://localhost:%d" % app.port):
                return False
            site = self.headers.get("Sec-Fetch-Site")
            return site in (None, "same-origin", "none")

        def _cookie_token(self):
            raw = self.headers.get("Cookie") or ""
            for part in raw.split(";"):
                k, _, v = part.strip().partition("=")
                if k == COOKIE:
                    return v
            return None

        def _session_cookie(self, token, clear=False):
            if clear:
                return "%s=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0" % COOKIE
            return "%s=%s; Path=/; HttpOnly; SameSite=Strict" % (COOKIE, token)

        def _body(self):
            if self.headers.get("Transfer-Encoding"):
                raise ValueError("chunked bodies are not accepted")
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0 or n > MAX_BODY:
                raise ValueError("the request is too large (limit 3 MB)")
            return self.rfile.read(n) if n else b""

        def _form(self, body):
            ctype = self.headers.get("Content-Type") or ""
            fields, files = {}, {}
            if ctype.startswith("application/x-www-form-urlencoded"):
                for k, vs in urllib.parse.parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True, max_num_fields=200).items():
                    fields[k] = vs if len(vs) > 1 or k == "categories" else vs[0]
            elif ctype.startswith("multipart/form-data"):
                msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
                    b"Content-Type: " + ctype.encode("latin-1") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
                if not msg.is_multipart():
                    raise ValueError("bad upload")
                for part in msg.iter_parts():
                    name = part.get_param("name", header="content-disposition")
                    if not name:
                        continue
                    data = part.get_payload(decode=True) or b""
                    fname = part.get_param("filename", header="content-disposition")
                    if fname is not None:
                        files[name] = (os.path.basename(fname), data)
                    else:
                        fields[name] = data.decode("utf-8", "replace")
            return fields, files

        def _page(self, html_text, code=200, headers=None):
            self._send(code, html_text, headers=headers)

        def _counts(self):
            return app.store.counts()

        # ------------------------------------------------------------------------------ dispatch
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

        def do_PUT(self):
            self._send(405, "Method not allowed")

        do_DELETE = do_PATCH = do_OPTIONS = do_PUT

        def _dispatch(self, method):
            if not self._host_ok():
                self._send(421, "Wrong host", "text/plain; charset=utf-8")
                return
            url = urllib.parse.urlsplit(self.path)
            path, query = url.path, urllib.parse.parse_qs(url.query)
            try:
                body = self._body() if method == "POST" else b""
            except ValueError as e:
                self.close_connection = True
                self._send(413, str(e), "text/plain; charset=utf-8")
                return
            if path == "/static/app.css" and method == "GET":
                self._send(200, V.CSS, "text/css; charset=utf-8")
                return
            if method == "POST" and not self._origin_ok():
                self._send(403, "Cross-site request refused", "text/plain; charset=utf-8")
                return
            try:
                fields, files = self._form(body) if method == "POST" else ({}, {})
            except ValueError as e:
                self._send(400, str(e), "text/plain; charset=utf-8")
                return
            with app.lock:                         # one request at a time touches the store
                self._handle(method, path, query, fields, files)

        def _handle(self, method, path, query, fields, files):
            # first run
            if not app.store.exists():
                return self._setup(method, path, query, fields)
            if path == "/setup":
                self._redirect("/login")
                return
            if path == "/login":
                return self._login(method, fields)
            session = app.check_session(self._cookie_token())
            if session is None:
                if method == "GET" and path != "/favicon.ico":
                    self._redirect("/login", {"Set-Cookie": self._session_cookie("", clear=True)})
                else:
                    self._send(401, "Log in first", "text/plain; charset=utf-8")
                return
            if method == "POST" and not hmac.compare_digest(str(fields.get("csrf", "")), session["csrf"]):
                self._send(403, "Form expired: go back, reload the page and try again", "text/plain; charset=utf-8")
                return
            try:
                self._route(method, path, query, fields, files, session)
            except StoreError as e:
                self._page(V.message_page("Not done", str(e), session, self._counts()), 400)
            except vault.VaultError as e:
                self._page(V.message_page("Not done", str(e), session, self._counts()), 400)

        # ------------------------------------------------------------------------------ setup / login
        def _setup(self, method, path, query, fields):
            if path != "/setup":
                self._redirect("/setup")
                return
            token = (query.get("token") or [""])[0] if method == "GET" else fields.get("token", "")
            if not app.setup_token or not token or not hmac.compare_digest(token, app.setup_token):
                self._page(V.setup_needs_token(), 403)
                return
            if method == "GET":
                self._page(V.setup_page(token))
                return
            probs = vault.password_problems(fields.get("password", ""), fields.get("confirm", ""))
            if probs:
                self._page(V.setup_page(token, " ".join(probs)), 400)
                return
            app.store.create(fields["password"])
            app.setup_token = None
            s = app.new_session()
            self._redirect("/settings", {"Set-Cookie": self._session_cookie(s["token"])})

        def _login(self, method, fields):
            if method == "GET":
                self._page(V.login_page(wait=app.throttle_wait()))
                return
            s, msg = app.login(fields.get("password", ""))
            if s is None:
                self._page(V.login_page(error=msg), 401)
                return
            self._redirect("/items?state=pending", {"Set-Cookie": self._session_cookie(s["token"])})

        # ------------------------------------------------------------------------------ routes
        def _route(self, method, path, query, fields, files, session):
            st = app.store
            g = lambda k: (query.get(k) or [""])[0]
            if method == "GET":
                if path == "/":
                    self._redirect("/items?state=pending")
                elif path == "/items":
                    state = g("state") if g("state") in SC.STATES else "pending"
                    stream = g("stream") if g("stream") in SC.STREAMS else ""
                    self._page(V.items_page(session, self._counts(), st.items(state, stream or None), state, stream))
                elif path == "/add":
                    self._page(V.add_page(session, self._counts()))
                elif path == "/template.csv":
                    self._send(200, V.template_csv(), "text/csv; charset=utf-8",
                               {"Content-Disposition": 'attachment; filename="news-admin-template.csv"'})
                elif path.startswith("/item/"):
                    it = st.get(path[len("/item/"):])
                    if it is None:
                        self._page(V.message_page("Not found", "No such item.", session, self._counts()), 404)
                    else:
                        self._page(V.item_page(session, self._counts(), it, st.events(it["id"])))
                elif path == "/queue":
                    self._page(V.queue_page(session, self._counts(), st.public_preview(), st.held_back()))
                elif path == "/activity":
                    self._page(V.activity_page(session, self._counts(), st.events(limit=300)))
                elif path == "/settings":
                    self._settings(session)
                elif path.startswith("/settings/backup/"):
                    name = urllib.parse.unquote(path[len("/settings/backup/"):])
                    data = st.backup_bytes(name)
                    self._send(200, data, "application/octet-stream", {"Content-Disposition": 'attachment; filename="%s"' % name})
                else:
                    self._page(V.message_page("Not found", "No such page.", session, self._counts()), 404)
                return
            # POST
            if path == "/logout":
                app.end_session()
                self._redirect("/login", {"Set-Cookie": self._session_cookie("", clear=True)})
            elif path == "/quit":
                app.end_session()
                self._page(V.message_page("Closed", "The News Admin has locked the database and closed. Start it again from the desktop shortcut."),
                           headers={"Set-Cookie": self._session_cookie("", clear=True)})
                if app.on_quit:
                    threading.Thread(target=app.on_quit, daemon=True).start()
            elif path == "/add/paste":
                kind = fields.get("kind", "")
                if kind not in SC.KINDS:
                    raise StoreError("choose the type of news")
                self._added(session, P.parse_paste(fields.get("text", ""), kind))
            elif path == "/add/form":
                kind = fields.get("kind", "")
                if kind not in SC.KINDS:
                    raise StoreError("choose the type of news")
                form = {k: fields.get(k, "") for k in P.TEMPLATE_COLUMNS + P.OPTIONAL_COLUMNS if k != "kind"}
                self._added(session, P.parse_form(form, kind))
            elif path == "/add/upload":
                kind = fields.get("default_kind", "")
                if kind not in SC.KINDS:
                    raise StoreError("choose the type of news")
                name, data = files.get("file", ("", b""))
                low = name.lower()
                if low.endswith(".csv"):
                    res = P.parse_csv(data, kind)
                elif low.endswith(".xlsx"):
                    res = P.parse_xlsx(data, kind)
                else:
                    raise StoreError("upload a .csv or .xlsx file")
                self._added(session, res)
            elif path.startswith("/item/"):
                item_id, _, action = path[len("/item/"):].partition("/")
                self._item_action(session, item_id, action, fields)
            elif path == "/settings/backup":
                p = st.backup()
                self._settings(session, flash="Backup written: %s" % os.path.basename(p))
            elif path == "/settings/restore":
                name, data = files.get("file", ("", b""))
                safety = st.restore_backup(data, fields.get("password", ""))
                self._settings(session, flash="Restored. The data from before the restore was saved as %s. "
                                              "The admin password is now the backup's password." % os.path.basename(safety))
            elif path == "/settings/password":
                probs = vault.password_problems(fields.get("new", ""), fields.get("confirm", ""))
                if probs:
                    self._settings(session, error=" ".join(probs))
                    return
                try:
                    st.change_password(fields.get("old", ""), fields["new"])
                except vault.VaultError:
                    self._settings(session, error="The current password is wrong.")
                    return
                self._settings(session, flash="Password changed. Backups made before now still use the old password.")
            elif path == "/settings/directory":
                _, data = files.get("file", ("", b""))
                d = app.load_directory_bytes(data)
                self._settings(session, flash="Stock directory loaded: %d symbols." % len(d))
            else:
                self._send(404, "No such action", "text/plain; charset=utf-8")

        def _added(self, session, res):
            added, skipped = app.store.add_drafts(res.drafts, app.directory)
            self._page(V.add_result_page(session, self._counts(), added, skipped, res.problems, res.warnings))

        def _item_action(self, session, item_id, action, fields):
            st = app.store
            if action == "save":
                edit = {k: fields.get(k, "") for k in ("headline", "summary", "source_name", "source_url", "source_headline", "source_text",
                                                       "note", "date", "time")}
                cats = fields.get("categories", [])
                edit["categories"] = cats if isinstance(cats, list) else [cats]
                sym = fields.get("symbol") or fields.get("symbol_typed") or ""
                if isinstance(sym, list):
                    sym = sym[0]
                edit["symbol"] = sym
                it = st.edit(item_id, edit, app.directory)
                self._page(V.item_page(session, self._counts(), it, st.events(item_id), flash="Saved and re-checked."))
            elif action == "approve":
                st.approve(item_id, review_ticked=fields.get("rights_reviewed") == "yes", review_note=fields.get("review_note", ""))
                self._redirect("/item/%s" % item_id)
            elif action == "reject":
                st.reject(item_id, fields.get("reason", ""))
                self._redirect("/item/%s" % item_id)
            elif action == "restore":
                st.restore(item_id)
                self._redirect("/item/%s" % item_id)
            elif action == "unapprove":
                st.unapprove(item_id)
                self._redirect("/item/%s" % item_id)
            else:
                self._send(404, "No such action", "text/plain; charset=utf-8")

        def _settings(self, session, flash=None, error=None):
            info = {"data_dir": app.data_dir, "directory": app.directory_text(), "port": app.port}
            self._page(V.settings_page(session, self._counts(), info, app.store.list_backups(), error=error, flash=flash))

    return Handler


class LocalServer(http.server.ThreadingHTTPServer):
    """HTTP server on 127.0.0.1 only. Connections are read in threads (a slow connection cannot stall the page), but requests are
    handled one at a time under App.lock, so the in-memory database sees one change at a time."""
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, app, host=HOST):
        if host != HOST:
            raise ValueError("the News Admin only listens on 127.0.0.1")
        self.app = app
        super().__init__((host, app.port), make_handler(app))

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):          # Windows: no other program may bind this port while we run
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:                                                # elsewhere SO_REUSEADDR only allows a restart over TIME_WAIT
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        super().server_bind()
        if self.server_address[0] != HOST:
            raise ValueError("bound to %s, expected 127.0.0.1" % self.server_address[0])
        if self.app.port == 0:
            self.app.port = self.server_address[1]

    def shutdown_app(self):
        self.app.session = None
        self.app.store.lock()
