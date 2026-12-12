"""
Developer check (not part of the offline page): drive StockLensNewsAdmin.html in headless Chrome from a file:// URL, exactly as the
owner opens it, and record every network request, console message and dialog. Needs Playwright and Chrome; run by hand:

  python3 news_admin_web/dev/browser_check.py --chrome /usr/bin/google-chrome --shots DIR

It fails (exit 1) if the page makes any request other than loading its own file, logs an error, or opens a dialog.
"""
import argparse, json, os, sys, tempfile, re
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.dirname(HERE)
ROOT = os.path.dirname(WEB)
PAGE = "file://" + os.path.join(WEB, "StockLensNewsAdmin.html")
SAMPLES = os.path.join(WEB, "samples")
DIRECTORY = os.path.join(ROOT, "tests", "fixtures", "news_admin", "stock_directory_sample.json")
PW = "correct horse battery 42"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", default="/usr/bin/google-chrome")
    ap.add_argument("--shots", default=None)
    ap.add_argument("--directory", default=DIRECTORY)
    a = ap.parse_args()
    shots = a.shots
    failures, requests, console, dialogs = [], [], [], []
    tmp = tempfile.mkdtemp(prefix="na-web-")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=a.chrome, args=["--no-sandbox", "--no-proxy-server"])
        ctx = b.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
        pg = ctx.new_page()
        pg.on("request", lambda r: requests.append(r.url))
        pg.on("console", lambda m: console.append((m.type, m.text)))
        pg.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        pg.goto(PAGE)
        pg.wait_for_selector("text=Create a new vault")
        if shots: pg.screenshot(path=os.path.join(shots, "01-start.png"))
        # create
        create = pg.locator("section.card").nth(0)
        create.locator("input[name=pw]").fill(PW); create.locator("input[name=pw2]").fill(PW)
        create.locator("button").click()
        pg.wait_for_selector("text=Stock directory")
        pg.set_input_files("input[name=directory]", a.directory)
        pg.click("button:text-is('Load')")
        pg.wait_for_selector("text=Stock directory loaded")
        # import every sample
        for name, ex in (("nse_announcements_feed.xml", "NSE"), ("nse_announcements_page.html", "NSE"), ("bse_announcements_feed.xml", "BSE"), ("bse_announcements_page.html", "BSE")):
            pg.click("button.tab:has-text('Import saved feed')")
            pg.select_option("select[name=exchange]", ex)
            pg.set_input_files("input[name=feed]", os.path.join(SAMPLES, name))
            pg.click("text=Read the file")
            pg.wait_for_selector("text=Add the ticked announcements to Pending")
            if shots and name == "nse_announcements_feed.xml": pg.screenshot(path=os.path.join(shots, "02-import-preview.png"), full_page=True)
            pg.click("text=Add the ticked announcements to Pending")
            pg.wait_for_selector("text=Nothing was approved or published")
        if shots: pg.screenshot(path=os.path.join(shots, "03-pending.png"))
        # open the LT order item, write a summary, approve with the rights tick
        pg.locator("button.link", has_text="Award of Order / Receipt of Order").first.click()
        pg.fill("textarea[name=summary]", "Larsen & Toubro said it received a significant-category order from a domestic power utility.")
        pg.click("text=Save and re-check")
        pg.wait_for_selector("text=Saved and re-checked")
        if shots: pg.screenshot(path=os.path.join(shots, "04-item.png"), full_page=True)
        pg.check("input[name=rights_reviewed]")
        pg.click("button:text-is('Approve')")
        try:
            pg.wait_for_selector("text=Approved. It is now in the publishing preview", timeout=8000)
        except Exception:
            print(pg.locator(".msgs").inner_text(), pg.locator("aside").inner_text()[:1500])
            raise
        pg.click("button.tab:has-text('Publishing preview')")
        pre = pg.locator("pre").inner_text()
        recs = json.loads(pre)
        if len(recs) != 1 or set(recs[0]) != {"schema_version", "id", "stream", "headline", "summary", "categories", "company", "symbol", "source_name", "source_type", "url", "published_at", "approved_at"}:
            failures.append("preview does not hold exactly one public record")
        if shots: pg.screenshot(path=os.path.join(shots, "05-preview.png"), full_page=True)
        # the page cannot reach the network, even when asked to from inside
        blocked = pg.evaluate("""async () => { try { await fetch('https://www.nseindia.com/'); return 'fetched'; } catch (e) { return 'blocked'; } }""")
        if blocked != "blocked": failures.append("fetch was not blocked")
        img = pg.evaluate("""() => new Promise(r => { const i = new Image(); i.onload = () => r('loaded'); i.onerror = () => r('blocked'); i.src = 'https://www.nseindia.com/favicon.ico'; })""")
        if img != "blocked": failures.append("image load was not blocked")
        # save (download), then reopen from the file in a fresh page
        pg.click("button.tab:has-text('Settings')")
        with pg.expect_download() as dl:
            pg.click("button:has-text('Save vault')")
        vault = os.path.join(tmp, dl.value.suggested_filename)
        dl.value.save_as(vault)
        data = open(vault, "rb").read()
        for secret in (b"Larsen", b"Award of Order", b"significant-category"):
            if secret in data: failures.append("plain text found in the saved vault: %r" % secret)
        if shots: pg.screenshot(path=os.path.join(shots, "06-settings.png"))
        pg2 = ctx.new_page()
        pg2.on("request", lambda r: requests.append(r.url))
        pg2.on("console", lambda m: console.append((m.type, m.text)))
        pg2.goto(PAGE)
        op = pg2.locator("section.card").nth(1)
        op.locator("input[name=vault]").set_input_files(vault)
        op.locator("input[name=pw]").fill("wrong password 123")
        op.locator("button").click()
        pg2.wait_for_selector("text=wrong password or damaged file")
        op = pg2.locator("section.card").nth(1)
        op.locator("input[name=vault]").set_input_files(vault)
        op.locator("input[name=pw]").fill(PW)
        op.locator("button").click()
        pg2.wait_for_selector("text=Opened")
        try:
            pg2.wait_for_selector("button.tab:has-text('Approved (1)')", timeout=5000)
        except Exception:
            failures.append("reopened vault does not show the approved item: " + pg2.locator("nav").inner_text())
        # hostile page: scripts in an imported file never run
        hostile = os.path.join(tmp, "hostile.html")
        open(hostile, "w").write("<html><body><script>alert('x')</script><table><tr><th>SYMBOL</th><th>SUBJECT</th><th>BROADCAST DATE/TIME</th></tr>"
                                 "<tr><td>LT</td><td><img src=x onerror=alert(1)>Order &lt;script&gt;alert(2)&lt;/script&gt;</td><td>11-Dec-2026 10:00:00</td></tr></table>"
                                 "<p>National Stock Exchange</p></body></html>")
        pg2.click("button.tab:has-text('Import saved feed')")
        pg2.set_input_files("input[name=feed]", hostile)
        pg2.click("text=Read the file")
        pg2.wait_for_selector("text=Add the ticked announcements to Pending")
        pg2.click("text=Add the ticked announcements to Pending")
        pg2.wait_for_selector("text=Nothing was approved or published")
        # lock and unlock
        pg2.click("button:has-text('Lock')")
        pg2.wait_for_selector("text=Locked")
        if shots: pg2.screenshot(path=os.path.join(shots, "07-locked.png"))
        pg2.fill("input[name=pw]", PW); pg2.click("button:has-text('Unlock')")
        pg2.wait_for_selector("text=Unlocked")
        b.close()
    own = [r for r in requests if not r.startswith("file://")]
    if own: failures.append("network requests: %s" % own)
    # the two deliberate test requests above are expected to be blocked by the Content-Security-Policy; anything else is an error
    errs = [c for c in console if c[0] == "error" and "violates the following Content Security Policy" not in c[1] and "Refused to" not in c[1]]
    if errs: failures.append("console errors: %s" % errs)
    if dialogs: failures.append("dialogs opened: %s" % dialogs)
    csp = [c for c in console if "Content Security Policy" in c[1]]
    print(json.dumps({"requests": requests, "csp_messages": csp, "dialogs": dialogs, "failures": failures}, indent=1))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
