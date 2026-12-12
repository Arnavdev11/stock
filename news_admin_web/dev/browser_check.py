"""
Developer check (not part of the offline page): drive StockLensNewsAdmin.html in headless Chrome from a file:// URL, exactly as the
owner opens it, and record every network request, console message and dialog. Needs Playwright, Chrome and Node.js; run by hand:

  python3 news_admin_web/dev/browser_check.py --chrome /usr/bin/google-chrome --shots DIR --report FILE.json

Flows checked: create, directory load, import of every sample, edit, approve with the rights tick, publishing preview, save,
reopen, wrong password, tampered vault, decompression-bomb vault, weakened-KDF vault, manual lock/unlock, idle lock after 15
minutes (browser clock fast-forwarded), password change, recovery from an older file, and hostile XSS imports (no script runs, no
element or handler is created). It fails (exit 1) on any network request, unexpected console error, dialog, or failed step.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.dirname(HERE)
ROOT = os.path.dirname(WEB)
PAGE = "file://" + os.path.join(WEB, "StockLensNewsAdmin.html")      # --page overrides (e.g. the delivered Final file)
SAMPLES = os.path.join(WEB, "samples")
DIRECTORY = os.path.join(ROOT, "tests", "fixtures", "news_admin", "stock_directory_sample.json")
PW = "correct horse battery 42"
PW2 = "a different long passphrase 9"

MAKE_HOSTILE_VAULTS = r"""
const NA = require(process.argv[1]); const fs = require("fs"), path = require("path"), zlib = require("zlib");
(async () => {
  const out = process.argv[2], pw = process.argv[3];
  const key = await NA.vault.createKey(pw);
  const bomb = zlib.gzipSync(Buffer.alloc(100 * 1024 * 1024, 0x20), { level: 9 });
  fs.writeFileSync(path.join(out, "bomb.slnvault"), await NA.vault._sealCompressed(key, new Uint8Array(bomb)));
  const good = JSON.parse(await NA.vault.seal(key, NA.state.empty()));
  fs.writeFileSync(path.join(out, "weak-kdf.slnvault"), JSON.stringify({ ...good, kdf: { ...good.kdf, iterations: 1000 } }));
  const ct = NA.vault._unb64(good.data.ciphertext); ct[20] ^= 1;
  fs.writeFileSync(path.join(out, "tampered.slnvault"), JSON.stringify({ ...good, data: { ...good.data, ciphertext: NA.vault._b64(ct) } }));
  fs.writeFileSync(path.join(out, "short-salt.slnvault"), JSON.stringify({ ...good, kdf: { ...good.kdf, salt: NA.vault._b64(new Uint8Array(8)) } }));
})().catch((e) => { console.error(e); process.exit(1); });
"""

DOM_AUDIT = """() => {
  const all = Array.from(document.querySelectorAll('*'));
  const handlers = all.filter(e => Array.from(e.attributes).some(a => /^on/i.test(a.name))).map(e => e.tagName);
  return { xss: typeof window.__xss !== 'undefined' || typeof window.parent.__xss !== 'undefined', scripts: document.querySelectorAll('script').length,
    active: document.querySelectorAll('img,iframe,frame,svg,math,object,embed,form,base,meta[http-equiv=refresh],link,audio,video,source,style').length,
    styles: document.querySelectorAll('style').length, handlers: handlers,
    jsLinks: Array.from(document.querySelectorAll('[href],[src],[action],[formaction]')).map(e => e.getAttribute('href') || e.getAttribute('src') || '').filter(v => v && !v.startsWith('blob:')) };
}"""


class Check:
    def __init__(self):
        self.steps, self.failures = [], []

    def ok(self, name, cond, detail=""):
        self.steps.append({"step": name, "ok": bool(cond), "detail": detail})
        if not cond:
            self.failures.append(name + (": " + detail if detail else ""))


def open_vault(pg, path, pw):
    op = pg.locator("section.card").nth(1)
    op.locator("input[name=vault]").set_input_files(path)
    op.locator("input[name=pw]").fill(pw)
    op.locator("button").click()


def has(pg, selector, timeout=8000):
    try:
        pg.wait_for_selector(selector, timeout=timeout)
        return True
    except Exception:
        return False


def msg(pg):
    return pg.locator(".msgs").inner_text(timeout=5000)


def feature_checks(ctx, watch, ck, shots, tmp):
    """The remaining features of the brief, on a fresh vault: manual entry of all four kinds, directory missing, candidate pick,
    duplicate navigation, reject with reason / restore, unapprove, edit of an approved item, stream filter, activity history,
    discard import, original headline review, no publish control, and no browser storage used."""
    pg = ctx.new_page(); watch(pg); pg.goto(PAGE)
    c = pg.locator("section.card").nth(0)
    c.locator("input[name=pw]").fill(PW); c.locator("input[name=pw2]").fill(PW); c.locator("button").click()
    pg.wait_for_selector("text=Stock directory")
    # directory not loaded: symbols cannot verify
    pg.click("button.tab:has-text('Import saved feed')")
    pg.set_input_files("input[name=feed]", os.path.join(SAMPLES, "nse_announcements_page.html"))
    pg.click("text=Read the file"); pg.wait_for_selector("text=Add the ticked announcements to Pending")
    ck.ok("without the directory, symbols are not verified", "Directory not loaded" in pg.locator("table").inner_text())
    pg.click("button:has-text('Discard this import')")
    ck.ok("discard import adds nothing", has(pg, "text=Import discarded") and pg.locator("button.tab:has-text('Pending (0)')").count() == 1)
    pg.click("button.tab:has-text('Settings')")
    pg.set_input_files("input[name=directory]", DIRECTORY); pg.click("button:text-is('Load')"); pg.wait_for_selector("text=Stock directory loaded")

    def add(kind, **f):
        pg.click("button.tab:has-text('Add one item')")
        pg.select_option("select[name=kind]", kind)
        for k, v in f.items():
            loc = pg.locator("main [name=%s]" % k)
            loc.fill(v)
        pg.click("button:has-text('Add as pending')")
        return has(pg, "text=Added as pending")
    ok1 = add("official_press_release", headline="Cabinet clears a new semiconductor incentive tranche",
              summary="The Union Cabinet approved a further tranche of incentives for chip units, PIB said.", symbol="MARKET-WIDE",
              date="10-12-2026", time="15:30", source_name="PIB", source_url="https://pib.gov.in/PressReleasePage.aspx?PRID=0000001", categories="Policy")
    ck.ok("manual entry: official press release", ok1)
    ck.ok("PIB item is Clear and approvable without the tick", pg.locator(".rights.clear").count() == 1 and not pg.locator("button:text-is('Approve')").is_disabled())
    pg.click("button:text-is('Approve')"); ck.ok("approve a Clear item", has(pg, "text=Approved. It is now in the publishing preview"))
    ok2 = add("media_news", headline="Rupee firms as foreign inflows rise", summary="The rupee strengthened against the dollar, helped by fresh foreign inflows, a report said.",
              symbol="MARKET-WIDE", date="2026-12-11", time="21:15", source_name="Example Business Daily", source_url="https://www.livemint.com/markets/example-rupee-story")
    ck.ok("manual entry: media news (market-wide)", ok2 and pg.locator(".rights.review").count() == 1)
    ok3 = add("company_press_release", headline="Infosys announces a new AI delivery centre in Pune", summary="Infosys said it will open a delivery centre in Pune focused on AI services.",
              symbol="INFY", date="2026-12-10", time="10:00", source_name="Infosys", source_url="https://www.infosys.com/newsroom/press-releases/2026/example.html")
    ck.ok("manual entry: company press release (Clear on own site)", ok3 and pg.locator(".rights.clear").count() == 1)
    ok4 = add("exchange_announcement", headline="Bad symbol test", summary="A deliberately wrong symbol to check that verification blocks approval.",
              symbol="NOTREAL", date="2026-12-10", source_name="NSE", source_url="https://nsearchives.nseindia.com/corporate/x.pdf")
    ck.ok("manual entry: an unknown NSE symbol blocks approval", ok4 and "not in the NSE stock directory" in pg.locator("aside").inner_text() and pg.locator("button:text-is('Approve')").is_disabled())
    # import BSE feed -> candidate pick
    pg.click("button.tab:has-text('Import saved feed')"); pg.select_option("select[name=exchange]", "BSE")
    pg.set_input_files("input[name=feed]", os.path.join(SAMPLES, "bse_announcements_page.html"))
    pg.click("text=Read the file"); pg.wait_for_selector("text=Add the ticked announcements to Pending")
    pg.click("text=Add the ticked announcements to Pending"); pg.wait_for_selector("text=Nothing was approved or published")
    pg.locator("button.link", has_text="Receipt Of Order").first.click()
    ck.ok("company identification offers candidates", pg.locator("input[name=pick][value=LT]").count() == 1)
    ck.ok("original (source) headline is shown for review", pg.locator("input[name=source_headline]").input_value() == "Receipt Of Order")
    pg.check("input[name=pick][value=LT]")
    pg.fill("textarea[name=summary]", "Larsen & Toubro told BSE it received a significant order from a domestic power utility.")
    pg.click("text=Save and re-check"); pg.wait_for_selector("text=Saved and re-checked")
    aside = pg.locator("aside").inner_text()
    ck.ok("picking a candidate verifies the symbol", "symbol verified" in aside and "Pick company" not in aside)
    # duplicate: the same filing from NSE, then navigate between them
    pg.click("button.tab:has-text('Import saved feed')"); pg.select_option("select[name=exchange]", "NSE")
    pg.set_input_files("input[name=feed]", os.path.join(SAMPLES, "nse_announcements_feed.xml"))
    pg.click("text=Read the file"); pg.wait_for_selector("text=Add the ticked announcements to Pending")
    pg.click("text=Add the ticked announcements to Pending"); pg.wait_for_selector("text=Nothing was approved or published")
    pg.locator("button.link", has_text="(same filing listed again)").first.click()
    dup_links = pg.locator(".warnings button.link")
    ck.ok("duplicate is flagged on the item", dup_links.count() >= 1)
    first_title = pg.locator("main h1").inner_text()
    dup_links.first.click()
    ck.ok("duplicate link opens the other item", pg.locator("main h1").inner_text() != first_title)
    # reject with reason, restore, unapprove, edit-approved
    pg.click("button.tab:has-text('Pending')"); pg.locator("button.link", has_text="Rupee firms").first.click()
    pg.click("button:text-is('Reject')"); ck.ok("reject needs a reason", has(pg, "text=a rejection needs a reason"))
    pg.fill("input[name=reason]", "Duplicate of an earlier report"); pg.click("button:text-is('Reject')")
    ck.ok("reject with a reason", has(pg, "text=Rejected: Duplicate of an earlier report") and has(pg, "button.tab:has-text('Rejected (1)')"))
    pg.click("button:has-text('Restore to pending')"); ck.ok("restore a rejected item", has(pg, "text=Restored to pending"))
    pg.check("input[name=rights_reviewed]"); pg.click("button:text-is('Approve')"); has(pg, "text=Approved. It is now")
    pg.click("button:has-text('Move back to pending')"); ck.ok("move an approved item back to pending", has(pg, "text=Moved back to pending"))
    pg.click("button.tab:has-text('Approved')"); pg.locator("button.link", has_text="Cabinet clears").first.click()
    pg.fill("input[name=headline]", "Cabinet clears another semiconductor incentive tranche"); pg.click("text=Save and re-check")
    ck.ok("editing an approved item returns it to pending", has(pg, "text=Saving an approved item moves it back") or pg.locator(".badge:has-text('Pending')").count() >= 1)
    # stream filter
    pg.click("button.tab:has-text('Pending')"); pg.select_option("select[name=stream]", "business_market_headlines")
    streams = pg.locator("article .badge.stream").all_inner_texts()
    ck.ok("stream filter shows only that section", streams and all(t == "Business & Market Headlines" for t in streams))
    # activity history
    pg.click("button.tab:has-text('Activity')")
    act = pg.locator("table").inner_text()
    ck.ok("activity history records each decision", all(w in act for w in ("added", "approved", "rejected", "restored", "unapproved", "edited")))
    ck.ok("activity history holds no private text", "Duplicate of an earlier report" not in act)
    # no publishing control, nothing published
    ck.ok("no publish control anywhere", pg.locator("button:text-matches('^(publish|publish now|send|upload|export)$', 'i')").count() == 0 and pg.locator("button.tab:has-text('Published (0)')").count() == 1)
    # no browser storage of any kind
    st = pg.evaluate("""async () => ({ ls: localStorage.length, ss: sessionStorage.length, cookie: document.cookie,
        idb: (indexedDB.databases ? (await indexedDB.databases()).length : 0), caches: (self.caches ? (await caches.keys()).length : 0) })""")
    ck.ok("no localStorage, sessionStorage, cookies, IndexedDB or caches", st == {"ls": 0, "ss": 0, "cookie": "", "idb": 0, "caches": 0}, json.dumps(st))
    if shots: pg.screenshot(path=os.path.join(shots, "09-activity.png"), full_page=True)
    pg.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", default="/usr/bin/google-chrome")
    ap.add_argument("--shots", default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--page", default=None, help="the HTML file to test (default: news_admin_web/StockLensNewsAdmin.html)")
    a = ap.parse_args()
    global PAGE
    if a.page:
        PAGE = "file://" + os.path.abspath(a.page)
    shots, ck = a.shots, Check()
    requests, console, dialogs = [], [], []
    tmp = tempfile.mkdtemp(prefix="na-web-")
    subprocess.run(["node", "-e", MAKE_HOSTILE_VAULTS, os.path.join(WEB, "src", "core.js"), tmp, PW], check=True)
    subprocess.run(["node", os.path.join(ROOT, "tests", "news_admin_web_hostile.js"), tmp], check=True)

    def watch(pg):
        pg.on("request", lambda r: requests.append(r.url))
        pg.on("console", lambda m: console.append((m.type, m.text)))
        pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))

    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=a.chrome, args=["--no-sandbox", "--no-proxy-server"])
        ctx = b.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
        pg = ctx.new_page()
        watch(pg)
        pg.clock.install()
        pg.goto(PAGE)
        pg.wait_for_selector("text=Create a new vault")
        ck.ok("version shown", "version " in pg.locator("header").inner_text())
        # password strength is enforced in the page
        create = pg.locator("section.card").nth(0)
        create.locator("input[name=pw]").fill("short"); create.locator("input[name=pw2]").fill("short"); create.locator("button").click()
        ck.ok("weak password refused (length)", has(pg, "text=at least 12 characters"))
        create.locator("input[name=pw]").fill("aaaaaaaaaaaaaaaa"); create.locator("input[name=pw2]").fill("aaaaaaaaaaaaaaaa"); create.locator("button").click()
        ck.ok("weak password refused (variety)", has(pg, "text=more variety"))
        create.locator("input[name=pw]").fill(PW); create.locator("input[name=pw2]").fill(PW + "x"); create.locator("button").click()
        ck.ok("mismatched passwords refused", has(pg, "text=do not match"))
        if shots: pg.screenshot(path=os.path.join(shots, "01-start.png"))
        create = pg.locator("section.card").nth(0)
        create.locator("input[name=pw]").fill(PW); create.locator("input[name=pw2]").fill(PW)
        create.locator("button").click()
        pg.wait_for_selector("text=Stock directory")
        ck.ok("create vault", "Vault created" in msg(pg))
        pg.set_input_files("input[name=directory]", DIRECTORY)
        pg.click("button:text-is('Load')")
        pg.wait_for_selector("text=Stock directory loaded")
        for name, ex in (("nse_announcements_feed.xml", "NSE"), ("nse_announcements_page.html", "NSE"), ("bse_announcements_feed.xml", "BSE"), ("bse_announcements_page.html", "BSE")):
            pg.click("button.tab:has-text('Import saved feed')")
            pg.select_option("select[name=exchange]", ex)
            pg.set_input_files("input[name=feed]", os.path.join(SAMPLES, name))
            pg.click("text=Read the file")
            pg.wait_for_selector("text=Add the ticked announcements to Pending")
            if shots and name == "nse_announcements_feed.xml": pg.screenshot(path=os.path.join(shots, "02-import-preview.png"), full_page=True)
            pg.click("text=Add the ticked announcements to Pending")
            pg.wait_for_selector("text=Nothing was approved or published")
        ck.ok("import 4 samples (14 pending)", has(pg, "button.tab:has-text('Pending (14)')"))
        if shots: pg.screenshot(path=os.path.join(shots, "03-pending.png"))
        pg.locator("button.link", has_text="Award of Order / Receipt of Order").first.click()
        pg.fill("textarea[name=summary]", "Larsen & Toubro said it received a significant-category order from a domestic power utility.")
        pg.click("text=Save and re-check")
        pg.wait_for_selector("text=Saved and re-checked")
        if shots: pg.screenshot(path=os.path.join(shots, "04-item.png"), full_page=True)
        pg.click("button:text-is('Approve')")
        pg.wait_for_selector("text=rights_review_needed", timeout=5000)
        ck.ok("approve refused without the rights tick", "rights_review_needed" in msg(pg))
        pg.check("input[name=rights_reviewed]")
        pg.click("button:text-is('Approve')")
        pg.wait_for_selector("text=Approved. It is now in the publishing preview")
        pg.click("button.tab:has-text('Publishing preview')")
        recs = json.loads(pg.locator("pre").inner_text())
        ck.ok("preview has exactly the public fields", len(recs) == 1 and set(recs[0]) == {"schema_version", "id", "stream", "headline", "summary", "categories", "company", "symbol", "source_name", "source_type", "url", "published_at", "approved_at"})
        if shots: pg.screenshot(path=os.path.join(shots, "05-preview.png"), full_page=True)
        ck.ok("fetch from inside the page is blocked", pg.evaluate("""async () => { try { await fetch('https://www.nseindia.com/'); return 'fetched'; } catch (e) { return 'blocked'; } }""") == "blocked")
        ck.ok("image load is blocked", pg.evaluate("""() => new Promise(r => { const i = new Image(); i.onload = () => r('loaded'); i.onerror = () => r('blocked'); i.src = 'https://www.nseindia.com/favicon.ico'; })""") == "blocked")
        ck.ok("WebSocket is blocked", pg.evaluate("""() => new Promise(r => { try { const w = new WebSocket('wss://evil.example/'); w.onopen = () => r('open'); w.onerror = () => r('blocked'); setTimeout(() => r('blocked'), 1500); } catch (e) { r('blocked'); } })""") == "blocked")
        # save #1 (old password)
        pg.click("button.tab:has-text('Settings')")
        with pg.expect_download() as dl:
            pg.click("button:has-text('Save vault')")
        v1 = os.path.join(tmp, "v1-" + dl.value.suggested_filename); dl.value.save_as(v1)
        data = open(v1, "rb").read()
        ck.ok("saved vault holds no plain text", not any(s in data for s in (b"Larsen", b"Award of Order", b"significant-category", b"TITAN")))
        ck.ok("save clears the unsaved badge", pg.locator(".badge:has-text('Saved')").count() == 1)
        if shots: pg.screenshot(path=os.path.join(shots, "06-settings.png"))
        # manual lock / unlock keeps unsaved work
        pg.click("button.tab:has-text('Rejected')")
        pg.click("button:has-text('Lock')")
        pg.wait_for_selector("h2:text-is('Locked')")
        ck.ok("lock hides all data", "Larsen" not in pg.content())
        pg.fill("input[name=pw]", "wrong password 123"); pg.click("button:has-text('Unlock')")
        pg.wait_for_selector("text=wrong password or damaged file")
        ck.ok("unlock with a wrong password is refused", True)
        pg.fill("input[name=pw]", PW); pg.click("button:has-text('Unlock')")
        pg.wait_for_selector("text=Unlocked")
        ck.ok("unlock restores the work", has(pg, "button.tab:has-text('Approved (1)')"))
        # idle lock after 15 minutes (browser clock)
        pg.clock.fast_forward("14:00")
        ck.ok("no lock before 15 minutes", pg.locator("h2:text-is('Locked')").count() == 0)
        pg.clock.fast_forward("01:30")
        pg.wait_for_selector("h2:text-is('Locked')", timeout=5000)
        ck.ok("idle lock after 15 minutes", "Larsen" not in pg.content())
        if shots: pg.screenshot(path=os.path.join(shots, "07-locked.png"))
        pg.fill("input[name=pw]", PW); pg.click("button:has-text('Unlock')")
        pg.wait_for_selector("text=Unlocked")
        # password change, save #2 (new password)
        pg.click("button.tab:has-text('Settings')")
        cp = pg.locator("section.card", has_text="Change the password")
        cp.locator("input[name=old]").fill("wrong password 123"); cp.locator("input[name=nw]").fill(PW2); cp.locator("input[name=nw2]").fill(PW2)
        cp.locator("button").click()
        pg.wait_for_selector("text=wrong password or damaged file")
        ck.ok("password change refuses a wrong current password", True)
        cp = pg.locator("section.card", has_text="Change the password")
        cp.locator("input[name=old]").fill(PW); cp.locator("input[name=nw]").fill(PW2); cp.locator("input[name=nw2]").fill(PW2)
        cp.locator("button").click()
        pg.wait_for_selector("text=Password changed")
        ck.ok("password fields are cleared", all(x == "" for x in pg.eval_on_selector_all("input[type=password]", "els => els.map(e => e.value)")))
        with pg.expect_download() as dl:
            pg.click("button:has-text('Save vault')")
        v2 = os.path.join(tmp, "v2-" + dl.value.suggested_filename); dl.value.save_as(v2)

        # reopen in fresh pages
        pg2 = ctx.new_page(); watch(pg2); pg2.goto(PAGE)
        open_vault(pg2, v2, PW); pg2.wait_for_selector("text=wrong password or damaged file")
        ck.ok("new file refuses the old password", True)
        open_vault(pg2, v2, PW2); pg2.wait_for_selector("text=Opened")
        ck.ok("new file opens with the new password", has(pg2, "button.tab:has-text('Approved (1)')"))
        pg3 = ctx.new_page(); watch(pg3); pg3.goto(PAGE)
        open_vault(pg3, v1, PW); pg3.wait_for_selector("text=Opened")
        ck.ok("recovery: the older file still opens with the old password", has(pg3, "button.tab:has-text('Approved (1)')"))
        for name, expect in (("tampered.slnvault", "wrong password or damaged file"), ("bomb.slnvault", "larger than 64 MB"),
                             ("weak-kdf.slnvault", "unsupported key settings"), ("short-salt.slnvault", "wrong field length")):
            pg4 = ctx.new_page(); watch(pg4); pg4.goto(PAGE)
            open_vault(pg4, os.path.join(tmp, name), PW)
            try:
                pg4.wait_for_selector("text=" + expect, timeout=15000)
                ck.ok("hostile vault refused: " + name, pg4.locator("text=Create a new vault").count() == 1)
            except Exception:
                ck.ok("hostile vault refused: " + name, False, msg(pg4))
            pg4.close()
        # hostile XSS imports in the page
        for f in ("xss_feed.xml", "xss_page.html"):
            pg2.click("button.tab:has-text('Import saved feed')")
            pg2.select_option("select[name=exchange]", "NSE")
            pg2.set_input_files("input[name=feed]", os.path.join(tmp, f))
            pg2.click("text=Read the file")
            pg2.wait_for_selector("text=Add the ticked announcements to Pending")
            audit = pg2.evaluate(DOM_AUDIT)
            ck.ok("XSS preview inert: " + f, not audit["xss"] and audit["scripts"] == 1 and audit["active"] == audit["styles"] == 1 and not audit["handlers"] and not audit["jsLinks"], json.dumps(audit))
            pg2.click("text=Add the ticked announcements to Pending")
            pg2.wait_for_selector("text=Nothing was approved or published")
            pg2.locator("button.link").first.click()
            audit = pg2.evaluate(DOM_AUDIT)
            ck.ok("XSS item page inert: " + f, not audit["xss"] and audit["scripts"] == 1 and audit["active"] == 1 and not audit["handlers"] and not audit["jsLinks"], json.dumps(audit))
            ck.ok("XSS item cannot be approved: " + f, pg2.locator("button:text-is('Approve')").is_disabled())
        if shots: pg2.screenshot(path=os.path.join(shots, "08-xss-item.png"), full_page=True)
        feature_checks(ctx, watch, ck, shots, tmp)
        b.close()

    ck.ok("no network requests", not [r for r in requests if not r.startswith(("file://", "blob:"))], str([r for r in requests if not r.startswith(("file://", "blob:"))]))
    expected_blocked = [c for c in console if "violates the following Content Security Policy" in c[1]]
    errs = [c for c in console if c[0] == "error" and c not in expected_blocked and "Refused to" not in c[1]]
    ck.ok("no unexpected console errors", not errs, str(errs))
    ck.ok("no dialogs", not dialogs, str(dialogs))
    report = {"page_sha256": __import__("hashlib").sha256(open(PAGE[7:], "rb").read()).hexdigest(), "steps": ck.steps,
              "csp_blocks_seen": [c[1][:160] for c in expected_blocked], "requests": requests, "failures": ck.failures}
    if a.report:
        with open(a.report, "w") as f:
            json.dump(report, f, indent=1)
    print(json.dumps({"passed": sum(s["ok"] for s in ck.steps), "failed": len(ck.failures), "failures": ck.failures}, indent=1))
    return 1 if ck.failures else 0


if __name__ == "__main__":
    sys.exit(main())
