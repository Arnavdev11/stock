"""
news_admin/pages.py - the HTML of the local admin pages.

Plain server-rendered HTML forms: no JavaScript at all, so the Content-Security-Policy can forbid every script. Every value that
comes from input is escaped with h(). Private fields (pasted source text, notes, rejection reasons, rights notes) are shown only
on these local pages and are labelled as private.
"""
import html
import json
import urllib.parse

from .categories import CATEGORIES
from .parsing import TEMPLATE_COLUMNS
from .schema import STATES

APP_TITLE = "StockLens News Admin"
STREAM_LABEL = {"corporate_announcements": "Corporate Announcements", "business_market_headlines": "Business & Market Headlines"}
KIND_LABEL = {"exchange_announcement": "NSE/BSE announcement", "company_press_release": "Company press release",
              "official_press_release": "Official press release", "media_news": "Media / financial news"}
STATE_LABEL = {"pending": "Pending", "approved": "Approved", "rejected": "Rejected", "published": "Published", "withdrawn": "Withdrawn"}
RIGHTS_LABEL = {"blocked": "Blocked", "review": "Review", "clear": "Clear"}


def h(v):
    return html.escape("" if v is None else str(v), quote=True)


def when(published_at):
    """'2026-12-11T17:05:00+05:30' -> '11 Dec 2026, 17:05 IST'; '2026-12-11' -> '11 Dec 2026'."""
    import datetime as _dt
    if not published_at:
        return "no date"
    try:
        d = _dt.date.fromisoformat(published_at[:10])
    except ValueError:
        return published_at
    out = "%d %s %d" % (d.day, d.strftime("%b"), d.year)
    return out + (", %s IST" % published_at[11:16] if "T" in published_at else "")


def readable(code):
    """'rights_unclear_for_nse' -> 'Rights unclear for nse'; free text after ':' is kept as written."""
    head, sep, tail = (code or "").partition(":")
    head = head.replace("_", " ").strip()
    return (head[:1].upper() + head[1:]) + (sep + tail if sep else "")


def q(**kw):
    return urllib.parse.urlencode({k: v for k, v in kw.items() if v})


def layout(title, body, session=None, counts=None, active="", flash=None, error=None):
    nav = ""
    if session:
        c = counts or {}
        links = [("pending", "/items?state=pending", "Pending (%d)" % c.get("pending", 0)),
                 ("approved", "/items?state=approved", "Approved (%d)" % c.get("approved", 0)),
                 ("rejected", "/items?state=rejected", "Rejected (%d)" % c.get("rejected", 0)),
                 ("published", "/items?state=published", "Published (%d)" % c.get("published", 0)),
                 ("queue", "/queue", "Publishing queue"),
                 ("add", "/add", "Add news"),
                 ("activity", "/activity", "Activity"),
                 ("settings", "/settings", "Settings")]
        nav = ('<nav>%s<form method="post" action="/logout" class="inline"><input type="hidden" name="csrf" value="%s"><button class="link">Log out</button></form>'
               '<form method="post" action="/quit" class="inline2"><input type="hidden" name="csrf" value="%s"><button class="link">Close app</button></form></nav>' % (
            "".join('<a href="%s"%s>%s</a>' % (u, ' class="on"' if k == active else "", h(t)) for k, u, t in links), h(session["csrf"]), h(session["csrf"])))
    msgs = ""
    if flash:
        msgs += '<p class="flash">%s</p>' % h(flash)
    if error:
        msgs += '<p class="error">%s</p>' % h(error)
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="referrer" content="same-origin"><title>%s · %s</title><link rel="stylesheet" href="/static/app.css"></head>'
            '<body><header><span class="brand">%s</span><span class="local">Private · this computer only · 127.0.0.1</span></header>%s'
            '<main>%s%s</main></body></html>') % (h(title), APP_TITLE, APP_TITLE, nav, msgs, body)


def csrf_field(session):
    return '<input type="hidden" name="csrf" value="%s">' % h(session["csrf"])


# ---------------------------------------------------------------------------------------------------- setup / login

def setup_page(token, error=None):
    body = ('<section class="narrow"><h1>Set up the News Admin</h1>'
            '<p>Choose the admin password. It encrypts the private database on this computer. <strong>It cannot be recovered</strong>: '
            'if you forget it, the data and backups made with it cannot be opened.</p>'
            '<form method="post" action="/setup"><input type="hidden" name="token" value="%s">'
            '<label>Admin password (at least 12 characters)<input type="password" name="password" autocomplete="new-password" required minlength="12"></label>'
            '<label>Type it again<input type="password" name="confirm" autocomplete="new-password" required minlength="12"></label>'
            '<button>Create the encrypted database</button></form></section>') % h(token)
    return layout("Set up", body, error=error)


def setup_needs_token():
    body = ('<section class="narrow"><h1>Set up the News Admin</h1><p>Setup must be opened from the link the app opens when it starts. '
            'Close the app and start it again from the desktop shortcut.</p></section>')
    return layout("Set up", body)


def login_page(error=None, wait=0):
    note = '<p class="error">Too many attempts. Try again in %d seconds.</p>' % wait if wait else ""
    body = ('<section class="narrow"><h1>Log in</h1>%s<form method="post" action="/login">'
            '<label>Admin password<input type="password" name="password" autocomplete="current-password" required autofocus></label>'
            '<button>Unlock</button></form><p class="muted">The database stays encrypted until you log in, and is locked again when you log out, '
            'after 15 minutes without activity, or when the app closes.</p></section>') % note
    return layout("Log in", body, error=error)


# ---------------------------------------------------------------------------------------------------- lists

def badge(kind, text):
    return '<span class="badge %s">%s</span>' % (h(kind), h(text))


def item_card(it):
    comp = it["company"]
    who = comp["symbol"] if comp else ("Market-wide" if it["market_wide"] else "No symbol")
    flags = []
    if it["problems"]:
        flags.append(badge("blocked", "%d to fix" % len(it["problems"])))
    if it["duplicates"]:
        flags.append(badge("dup", "Possible duplicate"))
    if it["routine"]:
        flags.append(badge("muted", "Routine filing"))
    return ('<article class="card"><div class="meta">%s %s %s %s</div><h3><a href="/item/%s">%s</a></h3>'
            '<p class="summary">%s</p><div class="meta">%s · %s · %s</div><div class="chips">%s</div></article>') % (
        badge("stream", STREAM_LABEL[it["stream"]]), badge(it["rights"]["status"], "Rights: " + RIGHTS_LABEL[it["rights"]["status"]]),
        badge("state", STATE_LABEL[it["state"]]), " ".join(flags), h(it["id"]), h(it["headline"] or it["source_headline"] or "(no headline yet)"),
        h(it["summary"] or "(no summary yet)"), h(who), h(when(it["published_at"])), h(it["source_name"] or "no source"),
        "".join('<span class="chip">%s</span>' % h(c) for c in it["categories"]))


def items_page(session, counts, items, state, stream):
    tabs = "".join('<a href="/items?%s"%s>%s</a>' % (q(state=state, stream=k), ' class="on"' if k == stream else "", h(v))
                   for k, v in [("", "All")] + list(STREAM_LABEL.items()))
    cards = "".join(item_card(it) for it in items) or '<p class="muted">Nothing here.</p>'
    body = '<h1>%s</h1><div class="tabs">%s</div>%s' % (h(STATE_LABEL.get(state, state)), tabs, cards)
    return layout(STATE_LABEL.get(state, state), body, session, counts, active=state)


# ---------------------------------------------------------------------------------------------------- add

KIND_OPTIONS = list(KIND_LABEL.items())


def kind_select(name="kind", selected="exchange_announcement"):
    return '<select name="%s">%s</select>' % (name, "".join('<option value="%s"%s>%s</option>' % (k, " selected" if k == selected else "", h(v))
                                                         for k, v in KIND_OPTIONS))


def add_page(session, counts, error=None):
    body = ('<h1>Add news</h1><p class="muted">Everything you add starts as <strong>Pending</strong>. Nothing is published from this app.</p>'
            '<section><h2>Paste</h2><p>Paste rows copied from the NSE announcements table or a BSE announcement page, or rows from a spreadsheet. '
            'At most 1,000 characters per item: paste the facts and the link, not the whole filing or article.</p>'
            '<form method="post" action="/add/paste">%s<label>Type of news %s</label><label>Pasted rows<textarea name="text" rows="10" required></textarea></label>'
            '<button>Read the paste</button></form></section>'
            '<section><h2>Upload CSV or Excel</h2><p>Use the <a href="/template.csv">CSV template</a> (columns: %s). At most 2 MB and 500 rows. '
            'Excel formulas are kept as text and never calculated.</p>'
            '<form method="post" action="/add/upload" enctype="multipart/form-data">%s<label>Type of news when a row has no kind %s</label>'
            '<label>File (.csv or .xlsx)<input type="file" name="file" accept=".csv,.xlsx" required></label><button>Upload</button></form></section>'
            '<section><h2>One item</h2><form method="post" action="/add/form">%s<label>Type of news %s</label>%s<button>Add as pending</button></form></section>') % (
        csrf_field(session), kind_select(), h(", ".join(TEMPLATE_COLUMNS)), csrf_field(session), kind_select("default_kind"),
        csrf_field(session), kind_select(), item_fields({}))
    return layout("Add news", body, session, counts, active="add", error=error)


def add_result_page(session, counts, added, skipped, problems, warnings):
    rows = "".join(item_card(it) for it in added) or '<p class="muted">No new items.</p>'
    extra = ""
    if skipped:
        extra += "<p>%d already in the database (same link, date and headline): not added again.</p>" % len(skipped)
    if problems:
        extra += '<h2>Refused</h2><ul class="problems">%s</ul>' % "".join("<li>Row %s: %s</li>" % (h(p["row"]), h(p["problem"])) for p in problems)
    if warnings:
        extra += '<h2>Notes</h2><ul>%s</ul>' % "".join("<li>%s</li>" % h(w) for w in warnings)
    body = "<h1>Added %d item%s as pending</h1>%s%s" % (len(added), "" if len(added) == 1 else "s", extra, rows)
    return layout("Added", body, session, counts, active="add")


# ---------------------------------------------------------------------------------------------------- item

def field(label, name, value, kind="text", note="", rows=3, maxlength=None):
    ml = ' maxlength="%d"' % maxlength if maxlength else ""
    if kind == "textarea":
        inp = '<textarea name="%s" rows="%d"%s>%s</textarea>' % (name, rows, ml, h(value))
    else:
        inp = '<input type="%s" name="%s" value="%s"%s>' % (kind, name, h(value), ml)
    return '<label>%s%s%s</label>' % (h(label), ' <span class="muted">%s</span>' % h(note) if note else "", inp)


def item_fields(v):
    pub = v.get("published_at") or ""
    return "".join([
        field("Headline (your wording)", "headline", v.get("headline", ""), maxlength=160),
        field("Summary (your own, at most 2 lines)", "summary", v.get("summary", ""), "textarea", rows=3, maxlength=280),
        field("NSE symbol", "symbol", v.get("symbol", ""), note="or MARKET-WIDE for a headline"),
        field("Company name", "company", v.get("company", "")),
        field("Publication date", "date", v.get("date", pub[:10]), note="DD-MM-YYYY or YYYY-MM-DD"),
        field("Publication time (IST)", "time", v.get("time", pub[11:16] if "T" in pub else ""), note="HH:MM, optional"),
        field("Source name", "source_name", v.get("source_name", ""), maxlength=80),
        field("Original link (https)", "source_url", v.get("source_url", ""), "url", maxlength=500),
        field("Source headline as published", "source_headline", v.get("source_headline", ""), note="private"),
        field("Pasted source text", "source_text", v.get("source_text", ""), "textarea", note="private · max 1,000 characters", rows=4, maxlength=1000),
        field("Categories", "categories", v.get("categories", ""), note="e.g. Orders; Capex (optional)"),
        field("Private note", "note", v.get("note", ""), "textarea", note="private", rows=2, maxlength=500),
    ])


def _list(cls, title, xs):
    if not xs:
        return ""
    return '<div class="%s"><h3>%s</h3><ul>%s</ul></div>' % (cls, h(title), "".join("<li>%s</li>" % h(readable(x)) for x in xs))


def item_page(session, counts, it, events, error=None, flash=None):
    comp = it["company"] or {}
    rights = it["rights"]
    cats = "".join('<label class="check"><input type="checkbox" name="categories" value="%s"%s> %s</label>'
                   % (h(c), " checked" if c in it["categories"] else "", h(c)) for c in CATEGORIES)
    sugg = ", ".join("%s (%s)" % (s["category"], s["rule"]) for s in it["category_suggestions"])
    cands = ""
    if it["symbol_candidates"]:
        cands = '<fieldset><legend>Pick the company</legend>%s%s</fieldset>' % (
            "".join('<label class="check"><input type="radio" name="symbol" value="%s"> %s · %s</label>' % (h(c["symbol"]), h(c["symbol"]), h(c["name"]))
                    for c in it["symbol_candidates"]),
            '<label class="check"><input type="radio" name="symbol" value="MARKET-WIDE"> Market-wide</label>' if it["stream"] == "business_market_headlines" else "")
    pub = it["published_at"] or ""
    form = ''.join([
        field("Headline (your wording)", "headline", it["headline"], maxlength=160),
        field("Summary (your own, at most 2 lines)", "summary", it["summary"], "textarea", rows=3, maxlength=280),
        '<fieldset><legend>Categories</legend><div class="cats">%s</div><p class="muted">Suggested: %s</p></fieldset>' % (cats, h(sugg)),
        cands,
        field("NSE symbol", "symbol" if not it["symbol_candidates"] else "symbol_typed",
              comp.get("symbol", "MARKET-WIDE" if it["market_wide"] else ""), note="verified against the stock directory"),
        field("Publication date", "date", pub[:10]), field("Publication time (IST)", "time", pub[11:16] if "T" in pub else ""),
        field("Source name", "source_name", it["source_name"], maxlength=80),
        field("Original link (https)", "source_url", it["source_url"], "url", maxlength=500),
        field("Source headline as published", "source_headline", it["source_headline"], note="private"),
        field("Pasted source text", "source_text", it["source_text"], "textarea", note="private · never published", rows=4, maxlength=1000),
        field("Private note", "note", it["note"], "textarea", note="private · never published", rows=2, maxlength=500),
    ])
    actions = ""
    if it["state"] == "pending":
        tick = ""
        if rights["status"] == "review":
            tick = ('<label class="check"><input type="checkbox" name="rights_reviewed" value="yes"> I have reviewed the rights for this item</label>'
                    + field("Review note", "review_note", "", note="private, optional", maxlength=300))
        disabled = " disabled" if it["problems"] or rights["status"] == "blocked" else ""
        actions += ('<form method="post" action="/item/%s/approve" class="box">%s%s<button%s>Approve</button>%s</form>' % (
            h(it["id"]), csrf_field(session), tick, disabled, '<p class="muted">Fix the items in red first.</p>' if disabled else ""))
    if it["state"] in ("pending", "approved"):
        actions += ('<form method="post" action="/item/%s/reject" class="box">%s%s<button class="danger">Reject</button></form>' % (
            h(it["id"]), csrf_field(session), field("Reason (private)", "reason", "", maxlength=500)))
    if it["state"] == "approved":
        actions += '<form method="post" action="/item/%s/unapprove" class="box">%s<button>Move back to pending</button></form>' % (h(it["id"]), csrf_field(session))
    if it["state"] == "rejected":
        actions += ('<form method="post" action="/item/%s/restore" class="box">%s<p>Rejected: %s</p><button>Restore to pending</button></form>' % (
            h(it["id"]), csrf_field(session), h(it["rejection_reason"])))
    dups = "".join('<li><a href="/item/%s">%s</a> (%s)</li>' % (h(d["id"]), h(d["id"]), h(d["reason"].replace("_", " "))) for d in it["duplicates"])
    side = ''.join([
        '<div class="box rights %s"><h3>Rights: %s</h3><p>%s</p><p class="muted">%s</p>%s</div>' % (
            h(rights["status"]), h(RIGHTS_LABEL[rights["status"]]), h("; ".join(readable(r) for r in rights["reasons"]) or "Known reuse terms; attribution still required."),
            h(rights["terms_note"]), "<p>Reviewed %s</p>" % h(it["rights_review"]["at"]) if it["rights_review"] else ""),
        _list("problems", "Fix before approval", it["problems"]),
        '<div class="warnings"><h3>Possible duplicates</h3><ul>%s</ul></div>' % dups if dups else "",
        _list("warnings", "Notes", it["warnings"]),
        '<div class="box"><h3>Source</h3><p>%s · %s</p><p class="muted">%s · %s · symbol %s</p></div>' % (
            h(KIND_LABEL[it["kind"]]), h(STREAM_LABEL[it["stream"]]), h(it["source_name"]), h(it["source_url"]), h(it["symbol_status"].replace("_", " "))),
        '<div class="box"><h3>History</h3><ul class="muted">%s</ul></div>' % "".join("<li>%s · %s</li>" % (h(e["at"]), h(e["action"])) for e in events),
    ])
    body = ('<h1>%s</h1><p>%s %s</p><div class="cols"><form method="post" action="/item/%s/save" class="main">%s%s<button>Save and re-check</button>'
            '<p class="muted">Saving an approved item moves it back to pending.</p></form><aside>%s%s</aside></div>') % (
        h(it["headline"] or it["source_headline"] or "Untitled"), badge("state", STATE_LABEL[it["state"]]), badge("stream", STREAM_LABEL[it["stream"]]),
        h(it["id"]), csrf_field(session), form, actions, side)
    return layout("Item", body, session, counts, active=it["state"], error=error, flash=flash)


# ---------------------------------------------------------------------------------------------------- queue, activity, settings

def queue_page(session, counts, records, held):
    held_html = "".join("<li><a href=\"/item/%s\">%s</a>: %s</li>" % (h(it["id"]), h(it["headline"]), h("; ".join(why))) for it, why in held)
    body = ('<h1>Publishing queue</h1><p class="notice">Publishing is <strong>switched off</strong> in this version. This page only shows what an '
            'export would contain once Phase 3 is approved: approved items, public fields only. Nothing is written or sent.</p>'
            '<p>%d item%s ready.</p>%s<h2>Public preview</h2><pre>%s</pre>') % (
        len(records), "" if len(records) == 1 else "s",
        '<h2>Approved but held back</h2><ul class="problems">%s</ul>' % held_html if held_html else "",
        h(json.dumps(records, indent=2, ensure_ascii=False)))
    return layout("Publishing queue", body, session, counts, active="queue")


def activity_page(session, counts, events):
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (h(e["at"]), h(e["action"]), h(e["detail"])) for e in events)
    body = '<h1>Activity</h1><table><tr><th>When</th><th>Action</th><th>Detail</th></tr>%s</table>' % rows
    return layout("Activity", body, session, counts, active="activity")


def settings_page(session, counts, info, backups, error=None, flash=None):
    rows = "".join('<li><a href="/settings/backup/%s">%s</a> <span class="muted">%d KB</span></li>' % (h(b["name"]), h(b["name"]), max(1, b["bytes"] // 1024))
                   for b in backups) or '<li class="muted">No backups yet.</li>'
    body = ('<h1>Settings</h1>'
            '<section><h2>This computer</h2><ul><li>Data folder: <code>%s</code></li><li>Stock directory: %s</li>'
            '<li>Address: http://127.0.0.1:%d (this computer only)</li></ul></section>'
            '<section><h2>Backups</h2><p>Backups are encrypted and open only with the admin password that was set when they were made.</p>'
            '<form method="post" action="/settings/backup">%s<button>Create a backup now</button></form><ul>%s</ul></section>'
            '<section><h2>Restore a backup</h2><p>The current data is first saved as a backup. After a restore, log in with the backup&#39;s password.</p>'
            '<form method="post" action="/settings/restore" enctype="multipart/form-data">%s<label>Backup file (.slnbackup)<input type="file" name="file" accept=".slnbackup" required></label>'
            '<label>Password of that backup<input type="password" name="password" autocomplete="off" required></label><button class="danger">Restore</button></form></section>'
            '<section><h2>Change the admin password</h2><p>Older backups keep their old password.</p><form method="post" action="/settings/password">%s'
            '<label>Current password<input type="password" name="old" autocomplete="current-password" required></label>'
            '<label>New password<input type="password" name="new" autocomplete="new-password" required minlength="12"></label>'
            '<label>New password again<input type="password" name="confirm" autocomplete="new-password" required minlength="12"></label><button>Change password</button></form></section>'
            '<section><h2>Stock directory</h2><p>Load a newer <code>stock_directory.json</code> (public NSE symbol list) to verify symbols.</p>'
            '<form method="post" action="/settings/directory" enctype="multipart/form-data">%s<label>File<input type="file" name="file" accept=".json" required></label>'
            '<button>Load</button></form></section>') % (
        h(info["data_dir"]), h(info["directory"]), info["port"], csrf_field(session), rows, csrf_field(session), csrf_field(session), csrf_field(session))
    return layout("Settings", body, session, counts, active="settings", error=error, flash=flash)


def message_page(title, text, session=None, counts=None):
    return layout(title, '<section class="narrow"><h1>%s</h1><p>%s</p></section>' % (h(title), h(text)), session, counts)


CSS = """
:root{--ink:#1b2430;--muted:#5f6b7a;--line:#d9dee5;--bg:#f6f7f9;--card:#fff;--accent:#1f5fbf;--red:#b42318;--amber:#9a6700;--green:#1a7f37}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 "Segoe UI",system-ui,sans-serif;color:var(--ink);background:var(--bg)}
header{display:flex;justify-content:space-between;align-items:center;padding:10px 20px;background:#102a43;color:#fff}
.brand{font-weight:600}.local{font-size:12px;opacity:.8}
nav{display:flex;flex-wrap:wrap;gap:4px;padding:8px 20px;background:#fff;border-bottom:1px solid var(--line)}
nav a,.tabs a{padding:6px 10px;border-radius:6px;color:var(--ink);text-decoration:none}nav a.on,.tabs a.on{background:#e7eefb;color:var(--accent);font-weight:600}
main{max-width:1180px;margin:0 auto;padding:16px 20px 60px}h1{font-size:22px;margin:8px 0 12px}h2{font-size:17px;margin:18px 0 8px}h3{font-size:15px;margin:0 0 6px}
section,.box,.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin:0 0 12px}
.narrow{max-width:460px;margin:40px auto}.tabs{display:flex;gap:4px;margin-bottom:12px}
label{display:block;margin:0 0 10px;font-weight:600;font-size:13px}input[type=text],input[type=url],input[type=password],input:not([type]),textarea,select{display:block;width:100%;margin-top:4px;padding:7px 9px;border:1px solid #b8c1cc;border-radius:6px;font:inherit;font-weight:400}
label.check{display:flex;gap:6px;align-items:center;font-weight:400}.cats{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 12px}
fieldset{border:1px solid var(--line);border-radius:6px;margin:0 0 10px;padding:8px 10px}legend{font-weight:600;font-size:13px}
button{background:var(--accent);color:#fff;border:0;border-radius:6px;padding:8px 14px;font:inherit;font-weight:600;cursor:pointer}button[disabled]{background:#9aa5b1;cursor:not-allowed}
button.danger{background:var(--red)}button.link{background:none;color:var(--ink);padding:6px 10px;font-weight:400}form.inline{display:inline;margin-left:auto}form.inline2{display:inline}
.cols{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:16px}.cols form.main{background:#fff;border:1px solid var(--line);border-radius:8px;padding:14px 16px}
.badge{display:inline-block;font-size:12px;padding:2px 8px;border-radius:10px;background:#eef1f4;color:var(--muted);margin-right:4px}
.badge.blocked{background:#fdecea;color:var(--red)}.badge.review{background:#fff4d6;color:var(--amber)}.badge.clear{background:#e6f4ea;color:var(--green)}
.badge.dup{background:#fff4d6;color:var(--amber)}.badge.stream{background:#e7eefb;color:var(--accent)}
.card h3{font-size:16px;margin:6px 0}.card h3 a{color:var(--ink)}.summary{margin:0 0 6px}.meta{font-size:13px;color:var(--muted)}
.chip{display:inline-block;font-size:12px;border:1px solid var(--line);border-radius:10px;padding:1px 8px;margin:4px 4px 0 0}
.problems,.problems li{color:var(--red)}.problems h3{color:var(--red)}.warnings h3{color:var(--amber)}.problems,.warnings{margin:0 0 12px}
.rights.blocked{border-color:#f3b9b3}.rights.review{border-color:#f0d58a}.rights.clear{border-color:#a8d5b5}
.flash{background:#e6f4ea;border:1px solid #a8d5b5;padding:8px 12px;border-radius:6px}.error{background:#fdecea;border:1px solid #f3b9b3;padding:8px 12px;border-radius:6px;color:var(--red)}
.notice{background:#fff4d6;border:1px solid #f0d58a;padding:8px 12px;border-radius:6px}.muted{color:var(--muted);font-weight:400;font-size:13px}
pre{background:#0f1720;color:#e6edf3;padding:12px;border-radius:8px;overflow:auto;font-size:12px;white-space:pre-wrap;word-break:break-word}aside p,.box p{overflow-wrap:anywhere}table{border-collapse:collapse;width:100%;background:#fff}
td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;font-size:13px}code{font-size:13px}
@media (max-width:800px){.cols{grid-template-columns:1fr}.cats{grid-template-columns:1fr}}
"""


def template_csv():
    from .parsing import TEMPLATE_COLUMNS as C
    example = ["exchange_announcement", "11-12-2026", "17:05", "LT", "", "Your own headline", "Your own summary, at most 2 lines.",
               "NSE", "https://nsearchives.nseindia.com/corporate/example.pdf", "Orders", ""]
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(C)
    w.writerow(example)
    return buf.getvalue().encode("utf-8-sig")
