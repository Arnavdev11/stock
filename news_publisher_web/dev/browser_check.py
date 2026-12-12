"""
Developer check (never shipped): drive the News Admin page (signed export) and the Publisher page in headless Chrome from file://
URLs, with GitHub replaced by a local fake. Every request is recorded; any request to a host other than api.github.com fails the
check, and requests to api.github.com never leave the machine (they are answered by the fake below). No real token is used.

  python3 news_publisher_web/dev/browser_check.py --chrome /usr/bin/google-chrome --shots DIR --report FILE.json

Flows: create a vault and a publishing key, approve items, export (signed), lock/unlock, reopen the vault; in the Publisher: load
and check the export, refuse a classic token, connect, review, confirm, publish, read back, forget the token; publish a newer
export; refuse a replayed older export and an identical one; refuse a public repository, a wrong token and a tampered or stale
file; forget the token when idle; CSP blocks other hosts; no browser storage of any kind.
"""
import argparse
import base64
import hashlib
import json
import os
import re
import tempfile

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
PUBWEB = os.path.dirname(HERE)
ROOT = os.path.dirname(PUBWEB)
ADMIN = "file://" + os.path.join(ROOT, "news_admin_web", "StockLensNewsAdmin.html")
PUBLISHER = "file://" + os.path.join(PUBWEB, "StockLensNewsPublisher.html")
DIRECTORY = os.path.join(ROOT, "tests", "fixtures", "news_admin", "stock_directory_sample.json")
PW = "correct horse battery 42"
TOKEN = "github_pat_11AAAAAAA0FAKEFAKEFAKE_" + "f" * 59           # fake: only the local fake GitHub accepts it
ALLOWED = {("GET", "/repos/Arnavdev11/stocklens-news"), ("GET", "/repos/Arnavdev11/stocklens-news/branches/main"),
           ("GET", "/repos/Arnavdev11/stocklens-news/contents/news/approved_news.json?ref=main"),
           ("PUT", "/repos/Arnavdev11/stocklens-news/contents/news/approved_news.json"), ("GET", "/rate_limit")}
STORAGE = """async () => ({ ls: localStorage.length, ss: sessionStorage.length, cookie: document.cookie,
    idb: (indexedDB.databases ? (await indexedDB.databases()).length : 0), caches: (self.caches ? (await caches.keys()).length : 0) })"""
EMPTY = {"ls": 0, "ss": 0, "cookie": "", "idb": 0, "caches": 0}


class Check:
    def __init__(self):
        self.steps, self.failures = [], []

    def ok(self, name, cond, detail=""):
        self.steps.append({"step": name, "ok": bool(cond), "detail": detail})
        if not cond:
            self.failures.append(name + (": " + detail if detail else ""))


class FakeGitHub:
    def __init__(self):
        self.private, self.token, self.file, self.commits, self.calls = True, TOKEN, None, 0, []

    def handle(self, route):
        req = route.request
        url = req.url[len("https://api.github.com"):]
        self.calls.append({"method": req.method, "path": url, "auth": req.headers.get("authorization", ""), "body": req.post_data or ""})
        cors = {"access-control-allow-origin": "*", "access-control-allow-headers": "Authorization, Accept, Content-Type, X-GitHub-Api-Version",
                "access-control-allow-methods": "GET, PUT", "access-control-expose-headers": "X-RateLimit-Remaining, X-RateLimit-Reset, Retry-After"}
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=cors)

        def send(status, body, raw=False):
            route.fulfill(status=status, headers=dict(cors, **{"content-type": "application/json"}), body=body if raw else json.dumps(body))
        if req.headers.get("authorization") != "Bearer " + self.token:
            return send(401, {"message": "Bad credentials"})
        base = "/repos/Arnavdev11/stocklens-news"
        if req.method == "GET" and url == base:
            return send(200, {"full_name": "Arnavdev11/stocklens-news", "private": self.private, "archived": False, "permissions": {"push": True}})
        if req.method == "GET" and url == base + "/branches/main":
            return send(200, {"name": "main"})
        if url.startswith(base + "/contents/news/approved_news.json"):
            if req.method == "GET":
                if self.file is None:
                    return send(404, {"message": "Not Found"})
                return send(200, {"type": "file", "path": "news/approved_news.json", "sha": self.file[1], "size": len(self.file[0].encode()),
                                  "encoding": "base64", "content": base64.b64encode(self.file[0].encode()).decode()})
            if req.method == "PUT":
                b = json.loads(req.post_data)
                if (self.file and b.get("sha") != self.file[1]) or (not self.file and b.get("sha")):
                    return send(409, {"message": "does not match"})
                text = base64.b64decode(b["content"]).decode()
                self.commits += 1
                self.file = (text, hashlib.sha1((text + str(self.commits)).encode()).hexdigest())
                c = hashlib.sha1(("c%d" % self.commits).encode()).hexdigest()
                return send(201, {"content": {"path": "news/approved_news.json", "sha": self.file[1]},
                                  "commit": {"sha": c, "html_url": "https://github.com/Arnavdev11/stocklens-news/commit/" + c}})
        return send(404, {"message": "Not Found"})


def has(pg, text, timeout=8000):
    try:
        pg.wait_for_selector("text=" + text, timeout=timeout)
        return True
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", default="/usr/bin/google-chrome")
    ap.add_argument("--shots", default=None)
    ap.add_argument("--report", default=None)
    a = ap.parse_args()
    ck, shots, tmp = Check(), a.shots, tempfile.mkdtemp(prefix="np-web-")
    requests, console, dialogs, outside = [], [], [], []
    gh = FakeGitHub()

    def watch(pg):
        pg.on("request", lambda r: requests.append((r.method, r.url)))
        pg.on("console", lambda m: console.append((m.type, m.text)))
        pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))

    def save(dl, name):
        path = os.path.join(tmp, name)
        dl.save_as(path)
        return path

    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=a.chrome, args=["--no-sandbox", "--no-proxy-server"])
        ctx = b.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)

        def route_all(route):
            if route.request.url.startswith("https://api.github.com/"):
                return gh.handle(route)
            outside.append(route.request.url)
            return route.abort()
        ctx.route(re.compile(r"^https?://"), route_all)

        # ------------------------------------------------------------------ News Admin: key, approval, signed export
        pg = ctx.new_page(); watch(pg); pg.goto(ADMIN)
        c = pg.locator("section.card").nth(0)
        c.locator("input[name=pw]").fill(PW); c.locator("input[name=pw2]").fill(PW); c.locator("button").click()
        pg.wait_for_selector("text=Stock directory")
        ck.ok("admin page is version 1.1.0", "version 1.1.0" in pg.locator("header").inner_text())
        pg.set_input_files("input[name=directory]", DIRECTORY); pg.click("button:text-is('Load')"); pg.wait_for_selector("text=Stock directory loaded")

        def add(kind, **f):
            pg.click("button.tab:has-text('Add one item')")
            pg.select_option("select[name=kind]", kind)
            for k, v in f.items():
                pg.locator("main [name=%s]" % k).fill(v)
            pg.click("button:has-text('Add as pending')")
            pg.wait_for_selector("text=Added as pending")
            pg.click("button:text-is('Approve')")
            return has(pg, "Approved. It is now in the publishing preview")
        ck.ok("approve an official press release", add("official_press_release", headline="Cabinet clears a new semiconductor incentive tranche",
              summary="The Union Cabinet approved a further tranche of incentives for chip units, PIB said.", symbol="MARKET-WIDE", date="10-12-2026",
              time="15:30", source_name="PIB", source_url="https://pib.gov.in/PressReleasePage.aspx?PRID=0000001", categories="Policy", note="PRIVATE-NOTE-1"))
        ck.ok("approve a company press release", add("company_press_release", headline="Infosys announces a new AI delivery centre in Pune",
              summary="Infosys said it will open a delivery centre in Pune focused on AI services.", symbol="INFY", date="2026-12-10", time="10:00",
              source_name="Infosys", source_url="https://www.infosys.com/newsroom/press-releases/2026/example.html", note="PRIVATE-NOTE-2"))
        pg.click("button.tab:has-text('Publishing')")
        ck.ok("publishing tab explains that this page never connects", has(pg, "This page never connects to the internet"))
        ck.ok("export is disabled until a key exists", pg.locator("button:text-is('Export for publishing')").is_disabled())
        pg.click("button:text-is('Create the publishing key')")
        ck.ok("publishing key created", has(pg, "Publishing key created"))
        key_id = re.search(r"k_[0-9a-f]{16}", pg.locator("section.card").nth(0).inner_text()).group(0)
        if shots: pg.screenshot(path=os.path.join(shots, "10-admin-publishing.png"), full_page=True)
        pg.click("button:text-is('Export for publishing')")
        ck.ok("export needs the confirmation tick", has(pg, "tick the box to confirm the export"))
        pg.check("input[name=confirm_export]")
        with pg.expect_download() as d:
            pg.click("button:text-is('Export for publishing')")
        e1 = save(d.value, "export1.json")
        t1 = open(e1, encoding="utf-8").read()
        doc1 = json.loads(t1)
        ck.ok("export is signed by the vault's key and holds 2 items", doc1["payload"]["key_id"] == key_id and doc1["payload"]["count"] == 2)
        ck.ok("export holds no private text", not any(s in t1 for s in ("PRIVATE-NOTE", "wrapped_private", "source_text", "rights")))
        with pg.expect_download() as d:
            pg.click("button:has-text('Download the public key')")
        trust = open(save(d.value, "news_trust.json"), encoding="utf-8").read()
        ck.ok("public key file holds the public key only", json.loads(trust)["key_id"] == key_id and "wrapped" not in trust)
        with pg.expect_download() as d:
            pg.click("button:text-is('Save vault')")
        vault = save(d.value, "v.slnvault")
        ck.ok("the saved vault holds no plain key material", "BEGIN" not in open(vault).read() and json.loads(trust)["public_key"] not in open(vault).read())
        pg.click("button:text-is('Lock')")
        pg.locator("input[name=pw]").fill(PW); pg.click("button:text-is('Unlock')"); pg.wait_for_selector("text=Unlocked.")
        pg.click("button.tab:has-text('Publishing')"); pg.check("input[name=confirm_export]")
        with pg.expect_download() as d:
            pg.click("button:text-is('Export for publishing')")
        t2 = open(save(d.value, "export2.json"), encoding="utf-8").read()
        ck.ok("after lock and unlock the key signs again, with a higher number", json.loads(t2)["payload"]["sequence"] > doc1["payload"]["sequence"])
        ck.ok("admin page: no storage", pg.evaluate(STORAGE) == EMPTY)
        pg2 = ctx.new_page(); watch(pg2); pg2.goto(ADMIN)
        op = pg2.locator("section.card").nth(1)
        op.locator("input[name=vault]").set_input_files(vault); op.locator("input[name=pw]").fill(PW); op.locator("button").click()
        pg2.wait_for_selector("text=Opened")
        pg2.click("button.tab:has-text('Publishing')")
        ck.ok("reopened vault: the same key is unlocked", key_id in pg2.locator("main").inner_text() and not pg2.locator("button:text-is('Export for publishing')").is_disabled())
        pg2.check("input[name=confirm_export]")
        with pg2.expect_download() as d:
            pg2.click("button:text-is('Export for publishing')")
        e3 = save(d.value, "export3.json")
        ck.ok("reopened older vault still exports a higher number", json.loads(open(e3).read())["payload"]["sequence"] > json.loads(t2)["payload"]["sequence"])
        admin_requests = [r for r in requests if not r[1].startswith(("file:", "blob:", "data:"))]
        ck.ok("admin page made no network request", admin_requests == [], json.dumps(admin_requests))
        pg.close(); pg2.close()

        # ------------------------------------------------------------------ Publisher
        requests.clear()
        pp = ctx.new_page(); watch(pp); pp.goto(PUBLISHER)
        ck.ok("publisher page loads", "Connects only to api.github.com" in pp.locator("header").inner_text())

        def load(path):
            pp.set_input_files("input[name=export]", path)
            pp.click("button:text-is('Check the file')")
            pp.wait_for_timeout(300)
        load(e1)
        ck.ok("valid export accepted; the key id is shown", has(pp, "The file is valid and its signature checks") and key_id in pp.locator("#app").inner_text())
        pp.fill("input[name=token]", "ghp_" + "a" * 36); pp.click("button:text-is('Check the repository')")
        ck.ok("classic token refused before any request", has(pp, "Only a fine-grained token") and not gh.calls)
        ck.ok("token field cleared after use", pp.locator("input[name=token]").input_value() == "")
        pp.fill("input[name=token]", TOKEN); pp.click("button:text-is('Check the repository')")
        ck.ok("connected to the private repository", has(pp, "Connected to Arnavdev11/stocklens-news (private)"))
        ck.ok("first publication: 2 new", has(pp, "Nothing has been published yet") and "2 new" in pp.locator("#app").inner_text())
        ck.ok("publish disabled until confirmed", pp.locator("button:text-is('Publish to Website')").is_disabled())
        if shots: pp.screenshot(path=os.path.join(shots, "11-publisher-review.png"), full_page=True)
        pp.check("input[name=tick_final]")
        pp.click("button:text-is('Publish to Website')")
        ck.ok("published and read back identical", has(pp, "Published and read back from GitHub: identical"))
        ck.ok("committed byte for byte", gh.file and gh.file[0] == t1)
        ck.ok("token forgotten after publishing", has(pp, "No token is held") and pp.locator("input[name=token]").count() in (0, 1))
        link = pp.locator("a:has-text('Open the commit on GitHub')").get_attribute("href")
        ck.ok("commit link points to the news repository only", bool(re.match(r"^https://github\.com/Arnavdev11/stocklens-news/commit/[0-9a-f]{40}$", link or "")))
        if shots: pp.screenshot(path=os.path.join(shots, "12-publisher-done.png"), full_page=True)
        body = pp.evaluate("() => document.documentElement.outerHTML + Array.from(document.querySelectorAll('input')).map(i => i.value).join('|')")
        ck.ok("the token is nowhere in the page", TOKEN not in body)
        ck.ok("publisher: no storage", pp.evaluate(STORAGE) == EMPTY)
        # newer export, then replay attempts
        load(e3); pp.fill("input[name=token]", TOKEN); pp.click("button:text-is('Check the repository')"); pp.wait_for_selector("text=Review and publish")
        pp.check("input[name=tick_final]"); pp.click("button:text-is('Publish to Website')")
        ck.ok("newer export published", has(pp, "Published and read back") and gh.commits == 2)
        load(e1); pp.fill("input[name=token]", TOKEN); pp.click("button:text-is('Check the repository')")
        ck.ok("replayed older export is refused", has(pp, "older than the one on GitHub") and pp.locator("button:text-is('Publish to Website')").count() == 0)
        load(e3); pp.fill("input[name=token]", TOKEN); pp.click("button:text-is('Check the repository')")
        ck.ok("identical export: nothing to do", has(pp, "already on GitHub"))
        ck.ok("no commit for refused cases", gh.commits == 2)
        if shots: pp.screenshot(path=os.path.join(shots, "13-publisher-replay.png"), full_page=True)
        # wrong repository settings, wrong token
        gh.private = False
        load(e3); pp.fill("input[name=token]", TOKEN); pp.click("button:text-is('Check the repository')")
        ck.ok("public repository refused and token forgotten", has(pp, "is not private") and has(pp, "No token is held"))
        gh.private = True
        pp.fill("input[name=token]", "github_pat_" + "Z" * 82); pp.click("button:text-is('Check the repository')")
        ck.ok("wrong token: clear message", has(pp, "wrong, expired or revoked"))
        # tampered file
        bad = os.path.join(tmp, "tampered.json")
        open(bad, "w", encoding="utf-8").write(t1.replace("Cabinet clears", "Cabinet rejects"))
        load(bad)
        ck.ok("tampered export refused", has(pp, "This file cannot be published") and "changed after signing" in pp.locator("#app").inner_text())
        pretty = os.path.join(tmp, "pretty.json")
        open(pretty, "w", encoding="utf-8").write(json.dumps(doc1, indent=2))
        load(pretty)
        ck.ok("re-formatted export refused", "not_canonical" in pp.locator("#app").inner_text())
        # idle: the token is forgotten
        load(e3)
        pp.evaluate("() => { window.NP.IDLE_MS = 1200; }")
        pp.fill("input[name=token]", TOKEN); pp.click("button:text-is('Check the repository')"); pp.wait_for_selector("text=Review and publish")
        pp.wait_for_timeout(2500)
        ck.ok("token forgotten when idle", has(pp, "forgotten after 5 minutes") and has(pp, "No token is held"))
        # CSP: nothing but api.github.com
        r = pp.evaluate("""async () => { try { await fetch('https://example.com/x'); return 'fetched'; } catch (e) { return 'blocked'; } }""")
        r2 = pp.evaluate("""() => new Promise(res => { const i = new Image(); i.onload = () => res('loaded'); i.onerror = () => res('blocked'); i.src = 'https://example.com/i.png'; })""")
        ck.ok("CSP blocks fetch and images to other hosts", r == "blocked" and r2 == "blocked")
        ck.ok("no request ever reached a host other than api.github.com", outside == [], json.dumps(outside))
        pp.close()
        # stale export (the page clock moved 5 days on)
        ps = ctx.new_page(); watch(ps)
        import datetime as _dt
        ps.clock.install(time=_dt.datetime.fromisoformat(json.loads(open(e3).read())["payload"]["exported_at"]) + _dt.timedelta(hours=97))
        ps.goto(PUBLISHER)
        ps.set_input_files("input[name=export]", e3); ps.click("button:text-is('Check the file')")
        ck.ok("stale export refused (over 96 hours)", has(ps, "stale"))
        ps.close()
        b.close()

    api = [c for c in gh.calls if c["method"] != "OPTIONS"]
    ck.ok("every GitHub call is on the fixed allow-list", all((c["method"], c["path"]) in ALLOWED for c in api), json.dumps([(c["method"], c["path"]) for c in api]))
    ck.ok("the token only ever in the Authorization header", all(TOKEN not in c["path"] and TOKEN not in c["body"] for c in api))
    ck.ok("never Arnavdev11/stock", not any(re.search(r"Arnavdev11/stock(/|$|\?)", c["path"]) for c in api))
    errors = [m for m in console if m[0] == "error" and "example.com" not in m[1] and "Content Security Policy" not in m[1] and "401" not in m[1] and "Failed to load resource" not in m[1]]
    ck.ok("no unexpected console errors", not errors, json.dumps(errors))
    ck.ok("no dialogs", not dialogs, json.dumps(dialogs))
    report = {"passed": sum(s["ok"] for s in ck.steps), "failed": len(ck.failures), "failures": ck.failures, "steps": ck.steps,
              "github_calls": [(c["method"], c["path"]) for c in api]}
    if a.report:
        with open(a.report, "w") as f:
            json.dump(report, f, indent=1)
    print(json.dumps({k: report[k] for k in ("passed", "failed", "failures")}, indent=1))
    raise SystemExit(1 if ck.failures else 0)


if __name__ == "__main__":
    main()
